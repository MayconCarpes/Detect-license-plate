"""
CampusGuard - Sistema de Controle de Acesso Veicular
Desenvolvido para IFSULDEMINAS - Campus Machado

Sistema de detecção automática de placas veiculares usando OCR com GPU
"""

import cv2  # OpenCV - Processamento de vídeo e imagem
import easyocr  # EasyOCR - Reconhecimento óptico de caracteres
import sqlite3  # SQLite - Banco de dados local
import datetime  # Manipulação de datas e horas
import numpy as np  # Operações matemáticas e arrays
import re  # Expressões regulares para validação de placas
import time  # Controle de tempo e delays
import os  # Operações do sistema operacional
import torch  # PyTorch - Framework de deep learning

# Verifica se GPU CUDA está disponível
print(torch.cuda.is_available())  # Deve retornar True se GPU estiver configurada

# --- CONFIGURAÇÕES GLOBAIS ---

# Inicializa o leitor OCR com modelo em português e aceleração GPU
reader = easyocr.Reader(['pt'], gpu=True) 

# Padrão regex para validar placas brasileiras (Mercosul e antiga)
# Formato: ABC1D23 onde D pode ser letra ou número
PADRAO_PLACA = r'^[A-Z]{3}[0-9][A-Z0-9][0-9]{2}$'

# Tempo que a mensagem fica visível na tela após detecção
TEMPO_EXIBICAO_MENSAGEM = 15  # segundos

# --- BANCO DE DADOS ---

def iniciar_db():
    """
    Inicializa o banco de dados SQLite
    Cria as tabelas se não existirem
    Insere dados de teste (veículos, tipos, status)
    
    Returns:
        str: Nome do arquivo do banco de dados
    """
    global DB_NOME  # Variável global para acesso em outras funções
    
    # Nome do arquivo do banco de dados
    db_nome = 'campus_machado_novo.db'
    
    # Verifica se o banco já existe para não recriar
    if os.path.exists(db_nome):
        print(f"✅ Usando banco existente '{db_nome}'")
        DB_NOME = db_nome
        return db_nome
    
    # Se não existe, cria novo banco
    print("Criando novo banco de dados...")
    conn = sqlite3.connect(db_nome)
    cursor = conn.cursor()
    
    print("Criando estrutura do banco...")
    
    # --- TABELAS DE REFERÊNCIA ---
    
    # Tabela de tipos de cadastro (Servidor, Aluno, Visitante)
    cursor.execute('''
        CREATE TABLE tipo_cadastro (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            tipo TEXT UNIQUE NOT NULL,
            tempo_max_permanencia INTEGER NOT NULL  -- Tempo máximo em minutos
        )
    ''')
    
    # Tabela de tipos de veículo (Carro, Moto)
    cursor.execute('''
        CREATE TABLE tipo_veiculo (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            tipo TEXT UNIQUE NOT NULL
        )
    ''')
    
    # Tabela de status do veículo (Liberado, Bloqueado)
    cursor.execute('''
        CREATE TABLE status_veiculo (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            status TEXT UNIQUE NOT NULL
        )
    ''')
    
    # --- TABELA PRINCIPAL DE VEÍCULOS ---
    cursor.execute('''
        CREATE TABLE veiculos (
            placa TEXT PRIMARY KEY,  -- Placa sem hífen
            tipo_veiculo INTEGER NOT NULL,  -- FK para tipo_veiculo
            tipo_cadastro INTEGER NOT NULL,  -- FK para tipo_cadastro
            status INTEGER NOT NULL,  -- FK para status_veiculo
            proprietario TEXT NOT NULL,  -- Nome do dono
            observacoes TEXT,  -- Campo opcional para anotações
            FOREIGN KEY (tipo_veiculo) REFERENCES tipo_veiculo(id),
            FOREIGN KEY (tipo_cadastro) REFERENCES tipo_cadastro(id),
            FOREIGN KEY (status) REFERENCES status_veiculo(id)
        )
    ''')
    
    # --- TABELA DE LOG DE ACESSOS ---
    cursor.execute('''
        CREATE TABLE log_acessos (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            placa TEXT NOT NULL,  -- FK para veiculos
            hora_entrada DATETIME NOT NULL,  -- Timestamp de entrada
            hora_saida DATETIME,  -- Timestamp de saída (NULL se ainda dentro)
            tempo_permanencia INTEGER,  -- Duração em minutos
            observacao TEXT,  -- Observações sobre o acesso
            FOREIGN KEY (placa) REFERENCES veiculos(placa)
        )
    ''')
    
    # --- INSERÇÃO DE DADOS INICIAIS ---
    
    print("Inserindo dados de referência...")
    
    # Tipos de cadastro com tempo máximo de permanência
    cursor.execute("INSERT INTO tipo_cadastro (tipo, tempo_max_permanencia) VALUES ('Servidor', 480)")  # 8 horas
    cursor.execute("INSERT INTO tipo_cadastro (tipo, tempo_max_permanencia) VALUES ('Aluno', 240)")  # 4 horas
    cursor.execute("INSERT INTO tipo_cadastro (tipo, tempo_max_permanencia) VALUES ('Visitante', 60)")  # 1 hora
    
    # Tipos de veículo
    cursor.execute("INSERT INTO tipo_veiculo (tipo) VALUES ('Carro')")
    cursor.execute("INSERT INTO tipo_veiculo (tipo) VALUES ('Moto')")
    
    # Status possíveis
    cursor.execute("INSERT INTO status_veiculo (status) VALUES ('Liberado')")
    cursor.execute("INSERT INTO status_veiculo (status) VALUES ('Bloqueado')")
    
    # --- VEÍCULOS DE TESTE ---
    
    # Veículo liberado (Servidor)
    cursor.execute("""
        INSERT INTO veiculos (placa, tipo_veiculo, tipo_cadastro, status, proprietario) 
        VALUES ('ABC1234', 1, 1, 1, 'Reitoria')
    """)
    
    # Veículo bloqueado (Aluno inadimplente)
    cursor.execute("""
        INSERT INTO veiculos (placa, tipo_veiculo, tipo_cadastro, status, proprietario, observacoes) 
        VALUES ('ZZZ123', 1, 2, 2, 'Aluno Inadimplente', 'Pendencia financeira')
    """)
    
    conn.commit()
    conn.close()
    
    print(f"✅ Banco '{db_nome}' criado com sucesso!")
    print("✅ Veículos de teste: ABC1234 (Servidor), ZZZ123 (Bloqueado)")
    
    # Atualiza variável global
    DB_NOME = db_nome
    return db_nome

# --- FUNÇÕES DE CADASTRO ---

def cadastrar_veiculo_interativo(placa):
    """
    Cadastra um novo veículo de forma interativa
    Solicita informações do usuário via terminal
    
    Args:
        placa (str): Placa do veículo (já validada)
    
    Returns:
        bool: True se cadastro bem-sucedido, False caso contrário
    """
    print(f"\n🚗 CADASTRO DE NOVO VEÍCULO - PLACA: {placa}")
    print("-" * 50)
    
    # Solicita nome do proprietário (obrigatório)
    while True:
        nome_condutor = input("Nome do condutor/proprietário: ").strip()
        if nome_condutor:
            break
        print("❌ Nome é obrigatório!")
    
    # Solicita tipo de veículo
    print("\nTipo de veículo:")
    print("1 - Carro")
    print("2 - Moto")
    while True:
        try:
            tipo_veiculo = int(input("Escolha (1-2): "))
            if tipo_veiculo in [1, 2]:
                break
            else:
                print("❌ Opção inválida! Escolha 1 ou 2.")
        except ValueError:
            print("❌ Digite apenas números!")
    
    # Solicita tipo de cadastro
    print("\nTipo de cadastro:")
    print("1 - Servidor")
    print("2 - Aluno") 
    print("3 - Visitante")
    while True:
        try:
            tipo_cadastro = int(input("Escolha (1-3): "))
            if tipo_cadastro in [1, 2, 3]:
                break
            else:
                print("❌ Opção inválida! Escolha 1, 2 ou 3.")
        except ValueError:
            print("❌ Digite apenas números!")
    
    # Observações (opcional)
    observacoes = input("Observações (opcional): ").strip()
    if not observacoes:
        observacoes = None
    
    # Insere no banco de dados
    try:
        conn = sqlite3.connect(DB_NOME)
        cursor = conn.cursor()
        
        # INSERT com status 1 (Liberado) por padrão
        cursor.execute("""
            INSERT INTO veiculos (placa, tipo_veiculo, tipo_cadastro, status, proprietario, observacoes) 
            VALUES (?, ?, ?, 1, ?, ?)
        """, (placa, tipo_veiculo, tipo_cadastro, nome_condutor, observacoes))
        
        conn.commit()
        conn.close()
        
        print(f"✅ Veículo {placa} cadastrado com sucesso!")
        print(f"   Proprietário: {nome_condutor}")
        print(f"   Status: Liberado")
        return True
        
    except Exception as e:
        print(f"❌ Erro ao cadastrar: {e}")
        return False

# --- FUNÇÕES DE BLOQUEIO/DESBLOQUEIO ---

def bloquear_veiculo(placa, motivo=""):
    """
    Bloqueia um veículo no banco de dados
    Atualiza status para Bloqueado (id=2)
    
    Args:
        placa (str): Placa do veículo
        motivo (str): Motivo do bloqueio (salvo em observacoes)
    """
    conn = sqlite3.connect(DB_NOME)
    cursor = conn.cursor()
    
    # Atualiza status para 2 (Bloqueado)
    cursor.execute("""
        UPDATE veiculos 
        SET status = 2, 
            observacoes = ? 
        WHERE placa = ?
    """, (motivo, placa))
    
    conn.commit()
    conn.close()
    print(f"🚫 Veículo {placa} BLOQUEADO!")
    if motivo:
        print(f"   Motivo: {motivo}")

def desbloquear_veiculo(placa, motivo=""):
    """
    Desbloqueia um veículo no banco de dados
    Atualiza status para Liberado (id=1)
    
    Args:
        placa (str): Placa do veículo
        motivo (str): Motivo da liberação excepcional
    """
    conn = sqlite3.connect(DB_NOME)
    cursor = conn.cursor()
    
    # Monta texto de observação
    obs_texto = f"Liberado excepcionalmente: {motivo}" if motivo else "Liberado excepcionalmente"
    
    # Atualiza status para 1 (Liberado)
    cursor.execute("""
        UPDATE veiculos 
        SET status = 1, 
            observacoes = ? 
        WHERE placa = ?
    """, (obs_texto, placa))
    
    conn.commit()
    conn.close()
    print(f"✅ Veículo {placa} DESBLOQUEADO!")
    if motivo:
        print(f"   Motivo: {motivo}")

# --- PROCESSAMENTO DE PLACAS DETECTADAS ---

def processar_placa_detectada(placa):
    """
    Processa uma placa detectada pela câmera
    Determina o tipo de evento (entrada/saída)
    Solicita ações do usuário via terminal
    Registra no banco de dados
    
    Args:
        placa (str): Placa detectada
    
    Returns:
        tuple: (mensagem_principal, mensagem_secundaria, cor_BGR)
    """
    conn = sqlite3.connect(DB_NOME)
    cursor = conn.cursor()
    now = datetime.datetime.now()  # Timestamp atual
    
    # Busca dados completos do veículo com JOINs
    cursor.execute("""
        SELECT v.placa, tv.tipo as tipo_veiculo, tc.tipo as tipo_cadastro, 
               sv.status, tc.tempo_max_permanencia, v.proprietario, v.observacoes
        FROM veiculos v
        JOIN tipo_veiculo tv ON v.tipo_veiculo = tv.id
        JOIN tipo_cadastro tc ON v.tipo_cadastro = tc.id  
        JOIN status_veiculo sv ON v.status = sv.id
        WHERE v.placa = ?
    """, (placa,))
    
    veiculo = cursor.fetchone()
    
    # --- PLACA NÃO CADASTRADA ---
    if not veiculo:
        conn.close()
        print(f"🚨 PLACA NÃO CADASTRADA: {placa}")
        print("Deseja cadastrar este veículo agora?")
        resposta = input("Digite 'S' para SIM ou 'N' para NÃO: ").upper().strip()
        
        if resposta == 'S':
            # Cadastra interativamente
            if cadastrar_veiculo_interativo(placa):
                # Reprocessa após cadastro
                return processar_placa_detectada(placa)
            else:
                return f"{placa} - ERRO NO CADASTRO", "Tente novamente", (255, 0, 0)
        else:
            # Cadastra automaticamente como visitante temporário
            conn = sqlite3.connect(DB_NOME)
            cursor = conn.cursor()
            cursor.execute("""
                INSERT INTO veiculos (placa, tipo_veiculo, tipo_cadastro, status, proprietario) 
                VALUES (?, 1, 3, 1, 'Visitante Temporário')
            """, (placa,))
            conn.commit()
            
            # Busca dados do visitante recém-criado
            cursor.execute("""
                SELECT v.placa, tv.tipo, tc.tipo, sv.status, tc.tempo_max_permanencia, v.proprietario, v.observacoes
                FROM veiculos v
                JOIN tipo_veiculo tv ON v.tipo_veiculo = tv.id
                JOIN tipo_cadastro tc ON v.tipo_cadastro = tc.id  
                JOIN status_veiculo sv ON v.status = sv.id
                WHERE v.placa = ?
            """, (placa,))
            veiculo = cursor.fetchone()
    
    # Extrai dados do veículo
    placa_bd, tipo_veiculo, tipo_cadastro, status, tempo_max_min, proprietario, observacoes = veiculo
    
    # Verifica se há entrada em aberto (veículo está dentro)
    cursor.execute("SELECT id, hora_entrada FROM log_acessos WHERE placa = ? AND hora_saida IS NULL", (placa,))
    registro_aberto = cursor.fetchone()
    
    # --- CENÁRIO 1: VEÍCULO BLOQUEADO TENTANDO ENTRAR ---
    if status == 'Bloqueado' and not registro_aberto:
        print(f"🚫 VEÍCULO BLOQUEADO!")
        print(f"Proprietário: {proprietario}")
        if observacoes:
            print(f"Motivo: {observacoes}")
        
        print("\nAções disponíveis:")
        print("1 - Liberar acesso excepcionalmente")
        print("2 - Manter bloqueio (negar acesso)")
        print("0 - Cancelar")
        
        opcao = input("Escolha uma ação: ").strip()
        
        if opcao == '1':
            # Libera excepcionalmente
            motivo = input("Motivo da liberação excepcional: ")
            desbloquear_veiculo(placa, motivo)
            # Registra entrada
            cursor.execute("INSERT INTO log_acessos (placa, hora_entrada, observacao) VALUES (?, ?, ?)", 
                          (placa, now, f"Liberado excepcionalmente - {motivo}"))
            conn.commit()
            conn.close()
            return f"{placa} - LIBERADO EXCEPCIONALMENTE", f"{proprietario} - {motivo}", (0, 255, 0)
        
        elif opcao == '2':
            # Mantém bloqueio - registra entrada/saída imediata (negação)
            cursor.execute("""
                INSERT INTO log_acessos (placa, hora_entrada, hora_saida, tempo_permanencia, observacao) 
                VALUES (?, ?, ?, 0, 'ACESSO NEGADO - BLOQUEADO')
            """, (placa, now, now))
            conn.commit()
            conn.close()
            return f"{placa} - BLOQUEADO", "ACESSO NEGADO", (0, 0, 255)
        
        else:
            # Cancela ação
            conn.close()
            return "ACAO CANCELADA", "", (128, 128, 128)
    
    # --- CENÁRIO 2: VEÍCULO LIVRE ENTRANDO ---
    elif not registro_aberto:
        print(f"✅ ENTRADA DETECTADA")
        print(f"Placa: {placa}")
        print(f"Proprietário: {proprietario}")
        print(f"Tipo: {tipo_cadastro} - {tipo_veiculo}")
        if observacoes:
            print(f"Observações: {observacoes}")
        
        print("\nAções disponíveis:")
        print("1 - Liberar acesso normalmente")
        print("2 - Negar acesso e bloquear veículo")
        print("0 - Cancelar")
        
        opcao = input("Escolha uma ação (Enter = liberar): ").strip()
        
        if opcao == '2':
            # Nega acesso e bloqueia
            motivo = input("Motivo do bloqueio e saída forçada: ")
            bloquear_veiculo(placa, f"SAIDA FORCADA - {motivo}")
            # Registra entrada/saída imediata
            cursor.execute("""
                INSERT INTO log_acessos (placa, hora_entrada, hora_saida, tempo_permanencia, observacao) 
                VALUES (?, ?, ?, 0, ?)
            """, (placa, now, now, f"ACESSO NEGADO - SAIDA FORCADA - {motivo}"))
            conn.commit()
            conn.close()
            return f"{placa} - SAIDA FORCADA", f"BLOQUEADO - {motivo}", (0, 0, 255)
        
        elif opcao == '0':
            # Cancela
            conn.close()
            return "ACAO CANCELADA", "", (128, 128, 128)
        
        else:  # '1' ou Enter - Libera
            # Registra apenas entrada
            cursor.execute("INSERT INTO log_acessos (placa, hora_entrada) VALUES (?, ?)", (placa, now))
            conn.commit()
            conn.close()
            obs_txt = f"OBS: {observacoes}" if observacoes else ""
            return f"{placa} - {tipo_veiculo} {tipo_cadastro} - ENTRADA", f"{proprietario} {obs_txt}", (0, 255, 0)
    
    # --- CENÁRIO 3: VEÍCULO SAINDO ---
    else:
        # Extrai dados da entrada
        id_acesso, data_entrada_str = registro_aberto
        data_entrada = datetime.datetime.fromisoformat(data_entrada_str)
        
        # Calcula tempo de permanência
        duracao_segundos = (now - data_entrada).total_seconds()
        duracao_minutos = int(duracao_segundos / 60)
        
        print(f"🚪 SAÍDA DETECTADA")
        print(f"Placa: {placa}")
        print(f"Proprietário: {proprietario}")
        print(f"Tempo de permanência: {duracao_minutos} minutos")
        
        # Alerta se excedeu tempo máximo
        if duracao_minutos > tempo_max_min:
            print(f"⚠️ ALERTA: Tempo excedido! (Máximo: {tempo_max_min}min)")
        
        print("\nAções disponíveis:")
        print("1 - Liberar saída normalmente")
        print("2 - Bloquear veículo")
        print("0 - Cancelar")
        
        opcao = input("Escolha uma ação (Enter = liberar): ").strip()
        
        if opcao == '2':
            # Bloqueia o veículo
            motivo = input("Motivo do bloqueio: ")
            bloquear_veiculo(placa, motivo)
            info_texto = f"BLOQUEADO - {motivo}"
            cor_status = (0, 0, 255)  # Vermelho
        
        elif opcao == '0':
            # Cancela
            conn.close()
            return "ACAO CANCELADA", "", (128, 128, 128)
        
        else:
            # Libera normalmente
            info_texto = f"{proprietario}"
            cor_status = (0, 255, 0)  # Verde
            
            # Muda cor se tempo excedido
            if duracao_minutos > tempo_max_min:
                info_texto += f" | TEMPO EXCEDIDO ({duracao_minutos}/{tempo_max_min}min)"
                cor_status = (0, 165, 255)  # Laranja
        
        # Atualiza registro com hora de saída
        cursor.execute("UPDATE log_acessos SET hora_saida = ?, tempo_permanencia = ? WHERE id = ?", 
                      (now, duracao_minutos, id_acesso))
        conn.commit()
        conn.close()
        
        return f"{placa} - {tipo_veiculo} - SAIDA ({duracao_minutos}min)", info_texto, cor_status

# --- PROCESSAMENTO DE VÍDEO ---

def processar_video():
    """
    Função principal de processamento de vídeo
    Captura frames da webcam
    Aplica OCR para detectar placas
    Exibe interface visual com status
    Processa eventos de entrada/saída
    """
    print("Inicializando câmera...")
    cap = cv2.VideoCapture(0)  # 0 = câmera padrão
    
    # Verifica se câmera foi aberta
    if not cap.isOpened():
        print("❌ Erro: Não foi possível abrir a câmera!")
        print("Verifique se:")
        print("  - A câmera está conectada")
        print("  - Nenhum outro programa está usando a câmera")
        print("  - Você deu permissão para o Python acessar a câmera")
        input("\nPressione Enter para voltar ao menu...")
        return
    
    # Configura resolução da câmera
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, 800)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 600)
    
    print("✅ Câmera inicializada com sucesso!")
    print("Aguardando detecção de placas...")
    
    # --- VARIÁVEIS DE CONTROLE ---
    
    ultimo_processamento_ocr = 0  # Timestamp da última leitura OCR
    intervalo_ocr = 2.0  # Intervalo mínimo entre leituras OCR (segundos)
    
    # Variáveis de mensagem na tela
    msg_principal = "Aguardando veiculo..."
    msg_secundaria = ""
    cor_atual = (200, 200, 200)  # Cor do texto (BGR)
    
    tempo_inicio_mensagem = 0  # Quando a mensagem começou
    mensagem_ativa = False  # Se há mensagem sendo exibida
    TEMPO_MIN_NOVA_LEITURA = 5  # Tempo mínimo para nova leitura (segundos)

    try:
        # Loop principal de captura
        while True:
            ret, frame = cap.read()  # Captura frame
            
            if not ret:
                print("❌ Erro ao capturar frame da câmera!")
                break
            
            # Redimensiona frame para tamanho padrão
            frame = cv2.resize(frame, (800, 600))
            h, w, _ = frame.shape  # Altura e largura
            
            # --- DESENHA ROI (Região de Interesse) ---
            # Retângulo azul onde a placa deve estar posicionada
            roi_x, roi_y, roi_w, roi_h = int(w*0.3), int(h*0.4), int(w*0.4), int(h*0.3)
            cv2.rectangle(frame, (roi_x, roi_y), (roi_x+roi_w, roi_y+roi_h), (255, 0, 0), 2)
            roi = frame[roi_y:roi_y+roi_h, roi_x:roi_x+roi_w]  # Extrai região
            
            agora = time.time()
            tempo_decorrido_msg = agora - tempo_inicio_mensagem
            
            # Captura teclas pressionadas
            key = cv2.waitKey(1) & 0xFF
            
            # Verifica se mensagem expirou (15 segundos)
            if mensagem_ativa and tempo_decorrido_msg >= TEMPO_EXIBICAO_MENSAGEM:
                # Limpa mensagem
                mensagem_ativa = False
                msg_principal = "Aguardando veiculo..."
                msg_secundaria = ""
                cor_atual = (200, 200, 200)
                print("⏱️ Mensagem expirada (15s) - aguardando nova leitura")
            
            # Determina se pode processar nova placa
            pode_ler_nova_placa = (
                not mensagem_ativa or  # Sem mensagem ativa
                tempo_decorrido_msg >= TEMPO_MIN_NOVA_LEITURA  # Ou passou 5 segundos
            )
            
            # --- PROCESSAMENTO OCR ---
            # Só processa se:
            # 1. Passou intervalo mínimo (2s)
            # 2. Pode ler nova placa
            if (agora - ultimo_processamento_ocr > intervalo_ocr) and pode_ler_nova_placa:
                ultimo_processamento_ocr = agora
                
                # Converte para escala de cinza (melhora OCR)
                gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
                
                try:
                    # Aplica EasyOCR na ROI
                    leituras = reader.readtext(gray, detail=0)
                    
                    # Processa cada texto detectado
                    for texto in leituras:
                        # Remove hífens e espaços, converte para maiúscula
                        texto_limpo = texto.replace("-", "").replace(" ", "").upper()
                        
                        # Valida se é uma placa válida
                        if re.match(PADRAO_PLACA, texto_limpo):
                            # PLACA DETECTADA!
                            print(f"\n{'='*60}")
                            print(f"🚗 PLACA DETECTADA: {texto_limpo}")
                            print(f"{'='*60}")
                            
                            # Processa placa (entrada/saída)
                            resultado = processar_placa_detectada(texto_limpo)
                            msg_principal, msg_secundaria, cor_atual = resultado
                            
                            # Ativa mensagem na tela
                            tempo_inicio_mensagem = time.time()
                            mensagem_ativa = True
                            
                            print(f"Status: {msg_principal}")
                            print(f"{'='*60}\n")
                            break  # Para no primeiro resultado válido
                
                except Exception as e:
                    print(f"Erro OCR: {e}")

            # ========== INTERFACE VISUAL NA TELA ==========
            
            # --- CABEÇALHO (TOPO) ---
            cv2.rectangle(frame, (0, 0), (w, 60), (0, 0, 0), -1)  # Fundo preto
            
            # Título do sistema
            cv2.putText(frame, "CampusGuard - IFSULDEMINAS", (10, 25), 
                       cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 255), 2)
            
            # Instruções
            cv2.putText(frame, "Pressione 'Q' para voltar ao menu", (10, 50), 
                       cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1)
            
            # --- RODAPÉ (INFORMAÇÕES) ---
            tempo_decorrido = time.time() - tempo_inicio_mensagem
            
            # Se há mensagem ativa E não expirou
            if mensagem_ativa and tempo_decorrido < TEMPO_EXIBICAO_MENSAGEM:
                # Fundo preto para informações
                cv2.rectangle(frame, (0, h-120), (w, h), (0, 0, 0), -1)
                
                # Mensagem principal (placa e status)
                cv2.putText(frame, msg_principal, (20, h-80), 
                           cv2.FONT_HERSHEY_SIMPLEX, 0.7, cor_atual, 2)
                
                # Mensagem secundária (proprietário)
                if msg_secundaria:
                    cv2.putText(frame, msg_secundaria, (20, h-45), 
                               cv2.FONT_HERSHEY_SIMPLEX, 0.5, cor_atual, 1)
                
                # Barra de progresso (15 segundos)
                largura_barra = int(w * (1 - (tempo_decorrido / TEMPO_EXIBICAO_MENSAGEM)))
                if largura_barra > 0:
                    cv2.rectangle(frame, (0, h-10), (largura_barra, h), cor_atual, -1)
                
            else:
                # Modo aguardando (sem mensagem ativa)
                cv2.rectangle(frame, (0, h-60), (w, h), (0, 0, 0), -1)
                cv2.putText(frame, "Aguardando veiculo...", (20, h-25), 
                           cv2.FONT_HERSHEY_SIMPLEX, 0.7, (200, 200, 200), 2)

            # Exibe frame na janela
            cv2.imshow("CampusGuard - IFSULDEMINAS", frame)
            
            # Verifica se pressionou Q para sair
            if key == ord('q') or key == ord('Q'):
                print("\n✅ Encerrando câmera...")
                break
    
    except KeyboardInterrupt:
        print("\n⚠️ Execução interrompida pelo usuário")
    except Exception as e:
        print(f"\n❌ Erro inesperado: {e}")
        import traceback
        traceback.print_exc()
    finally:
        # Sempre libera recursos
        cap.release()
        cv2.destroyAllWindows()
        print("✅ Câmera desligada")

# --- RELATÓRIOS ---

def gerar_relatorio():
    """
    Gera relatório de todos os acessos registrados
    Exibe em formato tabular com:
    - Placa, Condutor, Entrada, Saída, Veículo, Status, Tempo
    """
    conn = sqlite3.connect(DB_NOME)
    cursor = conn.cursor()
    
    print("\n" + "="*140)
    print("=== RELATÓRIO DE ACESSOS ===".center(140))
    print("="*140)
    
    # Busca todos os acessos com JOIN
    cursor.execute("""
        SELECT l.placa, 
               v.proprietario, 
               l.hora_entrada, 
               l.hora_saida, 
               tv.tipo,
               sv.status,
               l.tempo_permanencia
        FROM log_acessos l
        JOIN veiculos v ON l.placa = v.placa
        JOIN tipo_veiculo tv ON v.tipo_veiculo = tv.id
        JOIN status_veiculo sv ON v.status = sv.id
        ORDER BY l.id DESC  -- Mais recentes primeiro
    """)
    
    registros = cursor.fetchall()
    
    if not registros:
        print("Nenhum acesso registrado.")
    else:
        # Cabeçalho da tabela
        print(f"{'Placa':<10} {'Condutor':<20} {'Entrada':<19} {'Saída':<19} {'Veículo':<8} {'Status':<10} {'Tempo':>8}")
        print("-" * 140)
        
        # Dados linha por linha
        for row in registros:
            placa = row[0]
            condutor = row[1][:18] if len(row[1]) > 18 else row[1]  # Limita tamanho
            
            # Formata data de entrada
            if row[2]:
                entrada_dt = datetime.datetime.fromisoformat(row[2])
                entrada = entrada_dt.strftime('%d/%m/%Y %H:%M:%S')
            else:
                entrada = "N/A".ljust(19)
            
            # Formata data de saída
            if row[3]:
                saida_dt = datetime.datetime.fromisoformat(row[3])
                saida = saida_dt.strftime('%d/%m/%Y %H:%M:%S')
            else:
                saida = "Em aberto".ljust(19)  # Ainda dentro
            
            tipo_veiculo = row[4]
            status = row[5]
            tempo = f"{row[6]:>3} min" if row[6] else "  0 min"
            
            # Imprime linha formatada
            print(f"{placa:<10} {condutor:<20} {entrada:<19} {saida:<19} {tipo_veiculo:<8} {status:<10} {tempo:>8}")
    
    print("="*140)
    conn.close()
    print("\nPressione Enter para voltar ao menu...")
    input()

def gerar_relatorio_veiculos_cadastrados():
    """
    Gera relatório de todos os veículos cadastrados
    Exibe em formato tabular com:
    - Placa, Proprietário, Cadastro, Veículo, Status, Observações
    """
    conn = sqlite3.connect(DB_NOME)
    cursor = conn.cursor()
    
    print("\n" + "="*120)
    print("=== VEÍCULOS CADASTRADOS ===".center(120))
    print("="*120)
    
    # Busca todos os veículos com JOIN
    cursor.execute("""
        SELECT v.placa, 
               v.proprietario, 
               tc.tipo as tipo_cadastro,
               tv.tipo as tipo_veiculo, 
               sv.status, 
               v.observacoes
        FROM veiculos v
        JOIN tipo_cadastro tc ON v.tipo_cadastro = tc.id
        JOIN tipo_veiculo tv ON v.tipo_veiculo = tv.id
        JOIN status_veiculo sv ON v.status = sv.id
        ORDER BY v.placa  -- Ordem alfabética
    """)
    
    registros = cursor.fetchall()
    
    if not registros:
        print("Nenhum veículo cadastrado.")
    else:
        # Cabeçalho
        print(f"{'Placa':<10} {'Proprietário':<25} {'Cadastro':<12} {'Veículo':<8} {'Status':<10} {'Observações':<30}")
        print("-" * 120)
        
        # Dados
        for row in registros:
            placa = row[0]
            proprietario = row[1][:23] if len(row[1]) > 23 else row[1]
            tipo_cadastro = row[2]
            tipo_veiculo = row[3]
            status = row[4]
            observacoes = row[5][:28] if row[5] and len(row[5]) > 28 else (row[5] if row[5] else "-")
            
            print(f"{placa:<10} {proprietario:<25} {tipo_cadastro:<12} {tipo_veiculo:<8} {status:<10} {observacoes:<30}")
    
    print("="*120)
    conn.close()
    print("\nPressione Enter para voltar ao menu...")
    input()

def gerenciar_status_veiculo():
    """
    Menu para bloquear/desbloquear veículos manualmente
    Solicita placa e permite alterar status
    """
    # Solicita placa
    placa = input("Digite a placa do veículo: ").upper().replace("-", "").replace(" ", "")
    
    # Valida formato
    if not re.match(PADRAO_PLACA, placa):
        print("❌ Placa inválida!")
        return
    
    conn = sqlite3.connect(DB_NOME)
    cursor = conn.cursor()
    
    # Busca veículo
    cursor.execute("""
        SELECT v.placa, v.proprietario, sv.status, v.observacoes
        FROM veiculos v
        JOIN status_veiculo sv ON v.status = sv.id
        WHERE v.placa = ?
    """, (placa,))
    
    veiculo = cursor.fetchone()
    
    if not veiculo:
        print(f"❌ Veículo {placa} não encontrado!")
        conn.close()
        return
    
    # Exibe dados atuais
    placa_bd, proprietario, status_atual, obs = veiculo
    
    print(f"\n{'='*50}")
    print(f"Veículo: {placa_bd}")
    print(f"Proprietário: {proprietario}")
    print(f"Status atual: {status_atual}")
    if obs:
        print(f"Observações: {obs}")
    print(f"{'='*50}")
    print("\n1 - Liberar veículo")
    print("2 - Bloquear veículo")
    print("0 - Cancelar")
    
    opcao = input("Escolha uma opção: ")
    
    if opcao == "1":
        # Libera (status 1)
        cursor.execute("UPDATE veiculos SET status = 1, observacoes = NULL WHERE placa = ?", (placa,))
        print(f"✅ Veículo {placa} LIBERADO!")
    elif opcao == "2":
        # Bloqueia (status 2)
        motivo = input("Motivo do bloqueio: ")
        cursor.execute("UPDATE veiculos SET status = 2, observacoes = ? WHERE placa = ?", (motivo, placa))
        print(f"🚫 Veículo {placa} BLOQUEADO!")
        print(f"   Motivo: {motivo}")
    
    conn.commit()
    conn.close()

# --- MENU PRINCIPAL ---

def menu_principal():
    """
    Menu principal do sistema
    Exibe opções e direciona para funcionalidades
    Loop infinito até escolher "Sair"
    """
    while True:
        print("\n" + "="*50)
        print("=== SISTEMA DE CONTROLE DE ACESSO ===")
        print("="*50)
        print("1 - Iniciar câmera")  # Detecção em tempo real
        print("2 - Relatório de acessos")  # Histórico de entradas/saídas
        print("3 - Relatório de veículos")  # Lista de veículos cadastrados
        print("4 - Cadastrar veículo manualmente")  # Adicionar novo veículo
        print("5 - Bloquear/Desbloquear veículo")  # Alterar status
        print("6 - Sair")  # Encerrar programa
        print("="*50)
        
        opcao = input("Escolha uma opção: ")
        
        if opcao == "1":
            processar_video()
        elif opcao == "2":
            gerar_relatorio()
        elif opcao == "3":
            gerar_relatorio_veiculos_cadastrados()
        elif opcao == "4":
            # Cadastro manual
            placa = input("Digite a placa (ex: ABC1234): ").upper().replace("-", "").replace(" ", "")
            if re.match(PADRAO_PLACA, placa):
                cadastrar_veiculo_interativo(placa)
            else:
                print("❌ Placa inválida!")
            print("\nPressione Enter para voltar ao menu...")
            input()
        elif opcao == "5":
            gerenciar_status_veiculo()
            print("\nPressione Enter para voltar ao menu...")
            input()
        elif opcao == "6":
            print("Encerrando sistema...")
            break
        else:
            print("❌ Opção inválida!")
            time.sleep(1)

# --- VARIÁVEL GLOBAL ---
DB_NOME = 'campus_machado_novo.db'

# --- PONTO DE ENTRADA ---
if __name__ == "__main__":
    iniciar_db()  # Cria/abre banco de dados
    menu_principal()  # Inicia sistema