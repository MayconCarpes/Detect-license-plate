import cv2
import easyocr
import sqlite3
import datetime
import numpy as np
import re
import time
import os

# --- CONFIGURAÇÕES ---
reader = easyocr.Reader(['en'], gpu=False) 
PADRAO_PLACA = r'^[A-Z]{3}[0-9][A-Z0-9][0-9]{2}$'

# Configuração de tempo de exibição na tela
TEMPO_EXIBICAO_MENSAGEM = 15 # segundos

# --- BANCO DE DADOS ---
def iniciar_db():
    # Nome único para garantir banco novo
    db_nome = 'campus_machado_novo.db'
    
    # Remove completamente se existir
    if os.path.exists(db_nome):
        try:
            os.remove(db_nome)
            print("Banco anterior removido.")
        except PermissionError:
            # Se não conseguir remover, usa nome com timestamp
            timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
            db_nome = f'campus_machado_{timestamp}.db'
            print(f"Criando novo banco: {db_nome}")
    
    conn = sqlite3.connect(db_nome)
    cursor = conn.cursor()
    
    print("Criando estrutura do banco...")
    
    # Tabela Tipo-Cadastro
    cursor.execute('''
        CREATE TABLE tipo_cadastro (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            tipo TEXT UNIQUE NOT NULL,
            tempo_max_permanencia INTEGER NOT NULL
        )
    ''')
    
    # Tabela Tipo-Veiculo
    cursor.execute('''
        CREATE TABLE tipo_veiculo (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            tipo TEXT UNIQUE NOT NULL
        )
    ''')
    
    # Tabela Status-Veiculo
    cursor.execute('''
        CREATE TABLE status_veiculo (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            status TEXT UNIQUE NOT NULL
        )
    ''')
    
    # Tabela Veículos
    cursor.execute('''
        CREATE TABLE veiculos (
            placa TEXT PRIMARY KEY,
            tipo_veiculo INTEGER NOT NULL,
            tipo_cadastro INTEGER NOT NULL,
            status INTEGER NOT NULL,
            proprietario TEXT NOT NULL,
            observacoes TEXT,
            FOREIGN KEY (tipo_veiculo) REFERENCES tipo_veiculo(id),
            FOREIGN KEY (tipo_cadastro) REFERENCES tipo_cadastro(id),
            FOREIGN KEY (status) REFERENCES status_veiculo(id)
        )
    ''')
    
    # Tabela Log
    cursor.execute('''
        CREATE TABLE log_acessos (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            placa TEXT NOT NULL,
            hora_entrada DATETIME NOT NULL,
            hora_saida DATETIME,
            tempo_permanencia INTEGER,
            observacao TEXT,
            FOREIGN KEY (placa) REFERENCES veiculos(placa)
        )
    ''')
    
    # Inserir dados básicos
    print("Inserindo dados de referência...")
    
    # Tipos de cadastro
    cursor.execute("INSERT INTO tipo_cadastro (tipo, tempo_max_permanencia) VALUES ('Servidor', 480)")
    cursor.execute("INSERT INTO tipo_cadastro (tipo, tempo_max_permanencia) VALUES ('Aluno', 240)")
    cursor.execute("INSERT INTO tipo_cadastro (tipo, tempo_max_permanencia) VALUES ('Visitante', 60)")
    
    # Tipos de veículo
    cursor.execute("INSERT INTO tipo_veiculo (tipo) VALUES ('Carro')")
    cursor.execute("INSERT INTO tipo_veiculo (tipo) VALUES ('Moto')")
    
    # Status de veículo
    cursor.execute("INSERT INTO status_veiculo (status) VALUES ('Liberado')")
    cursor.execute("INSERT INTO status_veiculo (status) VALUES ('Bloqueado')")
    
    # Veículos de teste
    cursor.execute("""
        INSERT INTO veiculos (placa, tipo_veiculo, tipo_cadastro, status, proprietario) 
        VALUES ('ABC1234', 1, 1, 1, 'Reitoria')
    """)
    
    cursor.execute("""
        INSERT INTO veiculos (placa, tipo_veiculo, tipo_cadastro, status, proprietario, observacoes) 
        VALUES ('ZZZ123', 1, 2, 2, 'Aluno Inadimplente', 'Pendencia financeira')
    """)
    
    conn.commit()
    conn.close()
    
    print(f"✅ Banco '{db_nome}' criado com sucesso!")
    print("✅ Veículos de teste: ABC1234 (Servidor), ZZZ123 (Bloqueado)")
    
    # Atualiza o nome globalmente
    global DB_NOME
    DB_NOME = db_nome
    return db_nome

def registrar_acesso(placa):
    conn = sqlite3.connect(DB_NOME)
    cursor = conn.cursor()
    now = datetime.datetime.now()
    
    # Busca dados completos do veículo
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
    
    info_texto = ""
    cor_status = (0, 255, 0) # Verde
    mensagem_principal = ""
    
    if not veiculo:
        # Cadastra como Visitante
        cursor.execute("""
            INSERT INTO veiculos (placa, tipo_veiculo, tipo_cadastro, status, proprietario) 
            VALUES (?, 1, 3, 1, 'Desconhecido')
        """, (placa,))
        conn.commit()
        
        # Busca novamente
        cursor.execute("""
            SELECT v.placa, tv.tipo, tc.tipo, sv.status, tc.tempo_max_permanencia, v.proprietario, v.observacoes
            FROM veiculos v
            JOIN tipo_veiculo tv ON v.tipo_veiculo = tv.id
            JOIN tipo_cadastro tc ON v.tipo_cadastro = tc.id  
            JOIN status_veiculo sv ON v.status = sv.id
            WHERE v.placa = ?
        """, (placa,))
        veiculo = cursor.fetchone()
        info_texto = "Novo Visitante Cadastrado"
    
    placa_bd, tipo_veiculo, tipo_cadastro, status, tempo_max_min, proprietario, observacoes = veiculo
    
    # VEÍCULO BLOQUEADO
    if status == 'Bloqueado':
        cursor.execute("""
            INSERT INTO log_acessos (placa, hora_entrada, hora_saida, tempo_permanencia, observacao) 
            VALUES (?, ?, ?, 0, 'ACESSO NEGADO - BLOQUEADO')
        """, (placa, now, now))
        conn.commit()
        conn.close()
        return f"{placa} - BLOQUEADO", "ACESSO NEGADO - NAO LIBERAR", (0, 0, 255)

    # Observações
    if observacoes:
        info_texto = f"OBS: {observacoes}"
        cor_status = (0, 255, 255) # Amarelo

    # Verifica entrada em aberto
    cursor.execute("SELECT id, hora_entrada FROM log_acessos WHERE placa = ? AND hora_saida IS NULL", (placa,))
    registro_aberto = cursor.fetchone()
    
    if registro_aberto:
        # SAÍDA
        id_acesso, data_entrada_str = registro_aberto
        data_entrada = datetime.datetime.fromisoformat(data_entrada_str)
        duracao_segundos = (now - data_entrada).total_seconds()
        duracao_minutos = int(duracao_segundos / 60)
        
        cursor.execute("UPDATE log_acessos SET hora_saida = ?, tempo_permanencia = ? WHERE id = ?", 
                      (now, duracao_minutos, id_acesso))
        
        mensagem_principal = f"{placa} - {tipo_veiculo} - SAIDA ({duracao_minutos}min)"
        
        if duracao_minutos > tempo_max_min:
            info_texto = f"ALERTA: Tempo excedido! ({duracao_minutos}/{tempo_max_min}min)"
            cor_status = (0, 0, 255)
    else:
        # ENTRADA
        cursor.execute("INSERT INTO log_acessos (placa, hora_entrada) VALUES (?, ?)", (placa, now))
        mensagem_principal = f"{placa} - {tipo_veiculo} {tipo_cadastro} - ENTRADA"

    conn.commit()
    conn.close()
    
    return mensagem_principal, info_texto, cor_status

def processar_video():
    cap = cv2.VideoCapture(0) 
    
    ultimo_processamento_ocr = 0
    intervalo_ocr = 2.0 
    
    # Variáveis para controle de exibição (Timer)
    msg_principal = "Aguardando veiculo..."
    msg_secundaria = ""
    cor_atual = (255, 255, 255)
    
    tempo_inicio_mensagem = 0 # Momento em que a mensagem apareceu
    mensagem_ativa = False    # Se tem uma mensagem valendo na tela

    while True:
        ret, frame = cap.read()
        if not ret: break
        
        frame = cv2.resize(frame, (800, 600))
        h, w, _ = frame.shape
        
        # Desenha a ROI (Área de interesse)
        roi_x, roi_y, roi_w, roi_h = int(w*0.3), int(h*0.4), int(w*0.4), int(h*0.3)
        cv2.rectangle(frame, (roi_x, roi_y), (roi_x+roi_w, roi_y+roi_h), (255, 0, 0), 2)
        roi = frame[roi_y:roi_y+roi_h, roi_x:roi_x+roi_w]
        
        # --- LÓGICA DO OCR ---
        # Só processa OCR se passar o tempo DO OCR E se não tiver mensagem ativa recente
        # (Isso evita ficar lendo a mesma placa enquanto mostra a mensagem de 15s)
        agora = time.time()
        
        pode_ler_nova_placa = (agora - tempo_inicio_mensagem > TEMPO_EXIBICAO_MENSAGEM)
        
        if (agora - ultimo_processamento_ocr > intervalo_ocr) and pode_ler_nova_placa:
            ultimo_processamento_ocr = agora
            gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
            
            try:
                leituras = reader.readtext(gray, detail=0)
                for texto in leituras:
                    texto_limpo = texto.replace("-", "").replace(" ", "").upper()
                    
                    if re.match(PADRAO_PLACA, texto_limpo):
                        # Detectou placa! Atualiza as mensagens e inicia o timer
                        msg_principal, msg_secundaria, cor_atual = registrar_acesso(texto_limpo)
                        
                        tempo_inicio_mensagem = time.time() # Reseta o relógio dos 15s
                        mensagem_ativa = True
                        print(f"Placa: {texto_limpo} | Status: {msg_principal}")
                        break
            except Exception as e:
                print(f"Erro: {e}")

        # --- CONTROLE DE EXIBIÇÃO NA TELA (15 SEGUNDOS) ---
        tempo_decorrido = time.time() - tempo_inicio_mensagem
        
        if tempo_decorrido < TEMPO_EXIBICAO_MENSAGEM and mensagem_ativa:
            # Mostra a mensagem do veículo detectado
            
            # Fundo preto para texto ficar legível
            cv2.rectangle(frame, (0, h-120), (w, h), (0, 0, 0), -1)
            
            # Mensagem Principal (Ex: Placa - Oficial - Entrada)
            cv2.putText(frame, msg_principal, (20, h-70), cv2.FONT_HERSHEY_SIMPLEX, 0.8, cor_atual, 2)
            
            # Mensagem Secundária (Ex: ACESSO NEGADO ou Alerta)
            if msg_secundaria:
                cv2.putText(frame, msg_secundaria, (20, h-25), cv2.FONT_HERSHEY_SIMPLEX, 0.7, cor_atual, 2)
                
            # Barra de progresso do tempo (Visual opcional bacana)
            largura_barra = int(w * (1 - (tempo_decorrido / TEMPO_EXIBICAO_MENSAGEM)))
            cv2.rectangle(frame, (0, h-10), (largura_barra, h), cor_atual, -1)
            
        else:
            # Passou 15s ou nada detectado: Limpa a tela
            mensagem_ativa = False
            msg_principal = "Aguardando proxima placa..."
            msg_secundaria = ""
            cor_atual = (200, 200, 200) # Cinza claro
            
            # Mostra apenas "Aguardando..." discreto
            cv2.rectangle(frame, (0, h-50), (w, h), (0, 0, 0), -1)
            cv2.putText(frame, msg_principal, (20, h-15), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 1)

        cv2.imshow("CampusGuard - IFSULDEMINAS", frame)
        if cv2.waitKey(1) & 0xFF == ord('q'):
            break
            
    cap.release()
    cv2.destroyAllWindows()

# --- RELATÓRIOS APRIMORADOS ---
def gerar_relatorio():
    conn = sqlite3.connect(DB_NOME)
    cursor = conn.cursor()
    
    print("\n--- RELATÓRIO DE ACESSOS ---")
    cursor.execute("""
        SELECT l.placa, v.proprietario, tc.tipo, tv.tipo, sv.status,
               l.hora_entrada, l.hora_saida, l.tempo_permanencia, l.observacao
        FROM log_acessos l
        JOIN veiculos v ON l.placa = v.placa
        JOIN tipo_cadastro tc ON v.tipo_cadastro = tc.id
        JOIN tipo_veiculo tv ON v.tipo_veiculo = tv.id
        JOIN status_veiculo sv ON v.status = sv.id
        ORDER BY l.id DESC LIMIT 10
    """)
    
    for row in cursor.fetchall():
        print(f"Placa: {row[0]} | Proprietário: {row[1]} | Tipo: {row[2]} | Veículo: {row[3]} | Status: {row[4]}")
        print(f"  Entrada: {row[5]} | Saída: {row[6]} | Permanência: {row[7]}min | Obs: {row[8]}")
        print("-" * 50)
    
    conn.close()

def gerar_relatorio_veiculos_cadastrados():
    conn = sqlite3.connect(DB_NOME)
    cursor = conn.cursor()
    
    print("\n--- VEÍCULOS CADASTRADOS ---")
    cursor.execute("""
        SELECT v.placa, v.proprietario, tc.tipo, tv.tipo, sv.status, v.observacoes
        FROM veiculos v
        JOIN tipo_cadastro tc ON v.tipo_cadastro = tc.id
        JOIN tipo_veiculo tv ON v.tipo_veiculo = tv.id
        JOIN status_veiculo sv ON v.status = sv.id
        ORDER BY v.placa
    """)
    
    for row in cursor.fetchall():
        print(f"Placa: {row[0]} | Proprietário: {row[1]} | Cadastro: {row[2]} | Tipo: {row[3]} | Status: {row[4]}")
        if row[5]: print(f"  Observações: {row[5]}")
        print("-" * 50)
    
    conn.close()

# Variável global para o nome do banco
DB_NOME = 'campus_machado_novo.db'

if __name__ == "__main__":
    iniciar_db()
    
    print("\n=== SISTEMA DE CONTROLE DE ACESSO ===")
    print("1 - Iniciar câmera")
    print("2 - Relatório de acessos")  
    print("3 - Relatório de veículos")
    opcao = input("Escolha: ")
    
    if opcao == "1":
        processar_video()
    elif opcao == "2":
        gerar_relatorio()
    elif opcao == "3":
        gerar_relatorio_veiculos_cadastrados()