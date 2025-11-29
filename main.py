import cv2
import easyocr
import sqlite3
import datetime
import numpy as np
import re
import time

# --- CONFIGURAÇÕES ---
reader = easyocr.Reader(['en'], gpu=False) 
PADRAO_PLACA = r'^[A-Z]{3}[0-9][A-Z0-9][0-9]{2}$'
TEMPO_LIMITE_SEGUNDOS = 60 

# Configuração de tempo de exibição na tela
TEMPO_EXIBICAO_MENSAGEM = 15 # segundos

# --- BANCO DE DADOS ---
def iniciar_db():
    conn = sqlite3.connect('campus_machado.db')
    cursor = conn.cursor()
    
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS veiculos (
            placa TEXT PRIMARY KEY,
            tipo TEXT, 
            status TEXT, 
            proprietario TEXT
        )
    ''')
    
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS acessos (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            placa TEXT,
            entrada DATETIME,
            saida DATETIME,
            observacao TEXT
        )
    ''')
    
    # Dados de teste
    try:
        cursor.execute("INSERT INTO veiculos VALUES ('ABC1234', 'OFICIAL', 'AUTORIZADO', 'Reitoria')")
        cursor.execute("INSERT INTO veiculos VALUES ('ZZZ123', 'PARTICULAR', 'BLOQUEADO', 'Aluno Inadimplente')")
        conn.commit()
    except sqlite3.IntegrityError:
        pass 
        
    conn.close()

def registrar_acesso(placa):
    conn = sqlite3.connect('campus_machado.db')
    cursor = conn.cursor()
    now = datetime.datetime.now()
    
    # 1. Verificar cadastro
    cursor.execute("SELECT tipo, status FROM veiculos WHERE placa = ?", (placa,))
    veiculo = cursor.fetchone()
    
    info_texto = ""
    cor_status = (0, 255, 0) # Verde (Padrão)
    mensagem_principal = ""
    
    if not veiculo:
        cursor.execute("INSERT INTO veiculos VALUES (?, 'PARTICULAR', 'VISITANTE', 'Desconhecido')", (placa,))
        conn.commit()
        veiculo = ('PARTICULAR', 'VISITANTE')
        info_texto = "Novo Visitante Cadastrado"
    
    tipo, status = veiculo
    
    # --- REGRA 1: VEÍCULO BLOQUEADO ---
    if status == 'BLOQUEADO':
        # Registra apenas a tentativa negada, mas não cria uma entrada aberta
        cursor.execute("INSERT INTO acessos (placa, entrada, saida, observacao) VALUES (?, ?, ?, ?)", 
                       (placa, now, now, 'ACESSO NEGADO - BLOQUEADO'))
        conn.commit()
        conn.close()
        
        # Retorna Vermelho e Texto de Bloqueio
        return f"{placa} - BLOQUEADO", "ACESSO NEGADO - NAO LIBERAR", (0, 0, 255)

    # --- REGRA DE ENTRADA/SAÍDA NORMAL ---
    if status == 'OBSERVACAO':
        info_texto = f"ATENCAO: Veiculo sob observacao"
        cor_status = (0, 255, 255) # Amarelo

    cursor.execute("SELECT id, entrada FROM acessos WHERE placa = ? AND saida IS NULL", (placa,))
    registro_aberto = cursor.fetchone()
    
    if registro_aberto:
        # SAÍDA
        id_acesso, data_entrada_str = registro_aberto
        data_entrada = datetime.datetime.fromisoformat(data_entrada_str)
        duracao = (now - data_entrada).total_seconds()
        
        cursor.execute("UPDATE acessos SET saida = ? WHERE id = ?", (now, id_acesso))
        mensagem_principal = f"{placa} - SAIDA ({int(duracao)}s)"
        
        if duracao > TEMPO_LIMITE_SEGUNDOS:
            info_texto = f"ALERTA: Tempo excedido!"
            cor_status = (0, 0, 255)
    else:
        # ENTRADA
        cursor.execute("INSERT INTO acessos (placa, entrada) VALUES (?, ?)", (placa, now))
        mensagem_principal = f"{placa} - {tipo} - ENTRADA"

    conn.commit()
    conn.close()
    
    return mensagem_principal, info_texto, cor_status

# --- PROCESSAMENTO ---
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

# --- RELATÓRIOS ---
def gerar_relatorio():
    conn = sqlite3.connect('campus_machado.db')
    cursor = conn.cursor()
    print("\n--- RELATÓRIO COMPLETO ---")
    cursor.execute("SELECT * FROM acessos ORDER BY id DESC")
    for row in cursor.fetchall():
        print(row)
    conn.close()

if __name__ == "__main__":
    iniciar_db()
    processar_video() # Já inicia direto a câmera para facilitar