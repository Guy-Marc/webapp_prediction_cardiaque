import sys
import os
sys.path.append('/home/ubuntu/mvp_milie_pt_mar01/backend')

import socket
import threading
import soundfile as sf
import numpy as np
from faster_whisper import WhisperModel
import webrtcvad
import logging
import time
import re
import queue
import subprocess
import spacy
from spacy.matcher import Matcher
import random
import requests
from datetime import datetime
from classifier import classifier_texte
import asyncio
import concurrent.futures

# OPTIMISATIONS MAJEURES POUR LATENCE
MODEL_PATH = "tiny"  # Changé de "medium" à "tiny" pour 10x plus rapide
DOWNLOAD_ROOT = "/home/ubuntu/NewProCallCenter/whisper_models"
AUDIO_DIR = "/tmp"
LOG_FILE = "/home/ubuntu/NewProCallCenter/logs/voicebot_agi_direct.log"
SAMPLE_RATE = 8000
AUDIO_GAIN = 1.0
MIN_AUDIO_DURATION = 0.1  # Réduit de 0.2 à 0.1
ENERGY_THRESHOLD = 0.003  # Réduit pour détecter plus facilement
SEGMENT_DURATION = 2  # Réduit de 5 à 2 secondes
SILENCE_TIMEOUT = 2  # Réduit de 5 à 2 secondes
VAD_MODE = 3  # Mode plus agressif (était 1)
TRANSCRIPTION_TIMEOUT_FACTOR = 0.3  # Réduit de 0.6 à 0.3
MAX_RECORDING_DURATION = 10  # Limite maximale
STREAM_CHUNK_SIZE = 1024

# TTS OPTIMISÉ - commande plus simple et rapide
TTS_COMMAND = "pico2wave -l fr-FR -w {output_file} \"{text}\" && sox {output_file} {output_file}_temp.wav norm -3 tempo 1.1 && mv {output_file}_temp.wav {output_file}"

# Messages optimisés (plus courts)
WELCOME_MESSAGE = "Bonjour, Observatoire du Service Public, comment puis-je vous aider ?"
PLEASE_REPEAT = "Merci de reformuler votre préoccupation"
CONFIRMATION_RETRY = "Répondez par oui ou non."
CONFIRMATION_MESSAGE_END = "Merci. Nous restons à votre disposition 24h/24."
REDIRECT_LOGIREC_MESSAGE = "Contactez le Centre Relation Usager au 1364 ou www.logirec.ci"
REDIRECT_LOGIREC_COMPLAINT_MESSAGE = "Soumettez votre préoccupation au 1364 ou www.logirec.ci"
REDIRECT_101_MESSAGE = "Contactez le centre d'appel gouvernement au 101 option 1 puis 9"
RECORD_SUCCESS_MESSAGE = "Votre préoccupation est enregistrée. Merci."
TRANSFER_AGENT_MESSAGE = "Transfert vers un agent spécialisé."
ASK_ANOTHER_CONCERN_MESSAGE = "Autre préoccupation ?"
ANOTHER_CONCERN_HELP_MESSAGE = "Comment puis-je vous aider ?"
FAREWELL_MESSAGE = "Merci et bonne {time_of_day}."

MAX_CONFIRMATION_ATTEMPTS = 1  # Réduit de 2 à 1
MAX_RECORDING_ATTEMPTS = 1  # Réduit de 2 à 1
API_URL = "http://127.0.0.1:5000/api/save_transcription"
API_TIMEOUT = 3  # Réduit de 10 à 3

os.makedirs(os.path.dirname(LOG_FILE), exist_ok=True)
logging.basicConfig(
    filename=LOG_FILE,
    level=logging.INFO,  # Changé de DEBUG à INFO
    format='%(asctime)s - %(levelname)s - %(message)s'
)

# Initialisation optimisée des modèles
try:
    # Modèle Whisper tiny pour vitesse maximale
    model = WhisperModel(MODEL_PATH, device="cpu", compute_type="int8", download_root=DOWNLOAD_ROOT, num_workers=1)
    vad = webrtcvad.Vad(VAD_MODE)
    logging.info(f"Whisper ({MODEL_PATH}, CPU) et VAD initialisés")
    print(f"Modèle Whisper ({MODEL_PATH}) et VAD chargés avec succès")
except Exception as e:
    logging.error("Erreur d'init Whisper/VAD : %s", str(e))
    print(f"Erreur d'init Whisper/VAD : {e}")
    exit(1)

# ThreadPoolExecutor pour parallélisation
executor = concurrent.futures.ThreadPoolExecutor(max_workers=4)

class OptimizedGrammaticalTransformer:
    def __init__(self):
        try:
            self.nlp = spacy.load("fr_core_news_sm")  # Modèle plus léger
        except IOError:
            print("Installez: python -m spacy download fr_core_news_sm")
            exit()
        
        # Patterns simplifiés pour rapidité
        self.quick_transforms = {
            r'\bje\b': 'vous',
            r"\bj'": 'vous ',
            r'\bme\b': 'vous',
            r'\bmon\b': 'votre',
            r'\bma\b': 'votre',
            r'\bmes\b': 'vos',
            r'\bappelle\b': 'appelez',
            r'\bveux\b': 'voulez',
            r'\bpeux\b': 'pouvez',
            r'\bai\b': 'avez'
        }

    def create_confirmation_message(self, original_transcription):
        # Transformation ultra-rapide par regex
        transformed = original_transcription.lower()
        for pattern, replacement in self.quick_transforms.items():
            transformed = re.sub(pattern, replacement, transformed, flags=re.IGNORECASE)
        
        cleaned = re.sub(r'\s+', ' ', transformed).strip()
        if not cleaned.endswith('.'):
            cleaned += '.'
        
        return f"Si je comprends bien, {cleaned} Confirmez-vous ?"

def agi_read_vars(conn):
    agi_env = {}
    conn.settimeout(2)  # Timeout réduit
    while True:
        line = b""
        try:
            while not line.endswith(b"\n"):
                chunk = conn.recv(1)
                if not chunk:
                    break
                line += chunk
            line = line.decode()
            if line.strip() == "":
                break
            if ":" in line:
                key, value = line.strip().split(":", 1)
                agi_env[key.strip()] = value.strip()
        except Exception as e:
            logging.error("Erreur lecture AGI vars: %s", str(e))
            break
    logging.info(f"Variables AGI reçues : {agi_env}")
    return agi_env

def agi_command(conn, cmd):
    try:
        conn.sendall((cmd.strip() + "\n").encode())
        response = b""
        while not response.endswith(b"\n"):
            response += conn.recv(1)
        response_text = response.decode().strip()
        if "511 Command Not Permitted" in response_text or "HANGUP" in response_text:
            raise Exception("Canal AGI mort")
        return response_text
    except Exception as e:
        logging.error("Erreur AGI command: %s", str(e))
        raise

def keep_alive(conn):
    try:
        response = agi_command(conn, "GET FULL VARIABLE ${CHANNEL(state)}")
        return True
    except Exception as e:
        logging.error("Erreur keep alive: %s", str(e))
        return False

def record_audio_optimized(conn, filename, timeout=SEGMENT_DURATION):
    """Version optimisée de l'enregistrement"""
    response = agi_command(conn, f"record file {filename} wav \"#\" {timeout*1000} q")
    return "200 result=0" in response

def vad_detect_voice_fast(audio_file):
    """Version ultra-rapide de la détection de voix"""
    try:
        audio, sample_rate = sf.read(audio_file)
        if sample_rate != SAMPLE_RATE:
            # Conversion rapide en mémoire
            import librosa
            audio = librosa.resample(audio, orig_sr=sample_rate, target_sr=SAMPLE_RATE)
        
        # VAD simplifié pour rapidité
        frame_duration = 30
        frame_size = int(SAMPLE_RATE * frame_duration / 1000)
        audio = (audio * 32767).astype(np.int16)
        
        # Ne teste que quelques frames pour rapidité
        test_frames = min(10, len(audio) // frame_size)
        voice_detected = 0
        
        for i in range(0, test_frames * frame_size, frame_size):
            frame = audio[i:i + frame_size]
            if len(frame) == frame_size:
                if vad.is_speech(frame.tobytes(), SAMPLE_RATE):
                    voice_detected += 1
        
        voice_ratio = voice_detected / test_frames if test_frames > 0 else 0
        return voice_ratio >= 0.1
        
    except Exception as e:
        logging.error(f"Erreur VAD rapide: {str(e)}")
        return False

def transcribe_audio_fast(audio_file, transcript_queue):
    """Version ultra-rapide de la transcription"""
    start_time = time.time()
    try:
        if not os.path.exists(audio_file):
            transcript_queue.put(("", 0))
            return
        
        # Paramètres optimisés pour vitesse maximale
        segments, info = model.transcribe(
            audio_file,
            beam_size=1,  # Réduit de 5 à 1
            language="fr",
            no_speech_threshold=0.5,  # Plus permissif
            log_prob_threshold=-1.5,  # Plus permissif
            word_timestamps=False,  # Désactivé pour rapidité
            vad_filter=False,  # Désactivé pour rapidité
            without_timestamps=True  # Plus rapide
        )
        
        text = " ".join([segment.text for segment in segments]).strip()
        # Nettoyage minimal
        text = re.sub(r'\b\d+\b', '', text).strip()
        
        duration = sf.info(audio_file).duration
        logging.info(f"Transcription rapide ({time.time() - start_time:.2f}s): {text}")
        transcript_queue.put((text, duration))
        
    except Exception as e:
        logging.error(f"Erreur transcription rapide: {str(e)}")
        transcript_queue.put(("", 0))

def create_tts_fast(text, output_file):
    """Version optimisée du TTS"""
    try:
        if os.path.exists(output_file):
            os.remove(output_file)
        
        # Commande TTS simplifiée
        escaped_text = text.replace('"', '\\"')
        cmd = TTS_COMMAND.format(text=escaped_text, output_file=output_file)
        
        result = os.system(cmd)
        if result != 0 or not os.path.exists(output_file):
            return False
            
        logging.info(f"TTS rapide créé: {output_file}")
        return True
        
    except Exception as e:
        logging.error(f"Erreur TTS rapide: {str(e)}")
        return False

def get_user_confirmation_fast(conn, reformulated_text, audio_files, thread_id):
    """Version rapide de la confirmation"""
    try:
        tts_file = f"{AUDIO_DIR}/tts_confirmation_{thread_id}.wav"
        audio_files.append(tts_file)
        
        if not create_tts_fast(reformulated_text, tts_file) or not keep_alive(conn):
            return False
            
        agi_command(conn, f"stream file {tts_file.replace('.wav', '')} \"\"")
        
        confirmation_file = f"{AUDIO_DIR}/confirmation_{thread_id}.wav"
        audio_files.append(confirmation_file)
        
        if not record_audio_optimized(conn, confirmation_file.replace('.wav', ''), timeout=5):
            return False
        
        # Transcription rapide
        confirmation_queue = queue.Queue()
        future = executor.submit(transcribe_audio_fast, confirmation_file, confirmation_queue)
        
        try:
            future.result(timeout=3)  # Timeout réduit
            confirmation_text, _ = confirmation_queue.get(timeout=1)
            confirmation_text = confirmation_text.lower().strip()
            
            positive_words = ['oui', 'yes', 'exact', 'correct', 'ok']
            negative_words = ['non', 'no', 'pas']
            
            if any(word in confirmation_text for word in positive_words):
                return True
            elif any(word in confirmation_text for word in negative_words):
                return False
            else:
                return True  # Par défaut, on accepte pour éviter les boucles
                
        except (concurrent.futures.TimeoutError, queue.Empty):
            return True  # Par défaut, on accepte
            
    except Exception as e:
        logging.error(f"Erreur confirmation rapide: {str(e)}")
        return True

def handle_classification_and_response_fast(conn, transcript, audio_files, thread_id, agi_env):
    """Version rapide de la classification et réponse"""
    try:
        # Classification en parallèle
        future = executor.submit(classifier_texte, transcript)
        
        try:
            nature, organisme, theme = future.result(timeout=2)
        except concurrent.futures.TimeoutError:
            # Classification par défaut si timeout
            nature, organisme, theme = "Observation", "OSPE", ""
        
        logging.info(f"Classification rapide - Nature: {nature}, Organisme: {organisme}")
        
        # Réponse rapide basée sur la classification
        if nature == "Information":
            message = REDIRECT_LOGIREC_MESSAGE if organisme.lower() == "fonction publique" else REDIRECT_101_MESSAGE
        elif nature in ["Observation", "Suggestion", "Motion", "Réclamation"]:
            if organisme.lower() == "fonction publique":
                message = REDIRECT_LOGIREC_COMPLAINT_MESSAGE
            else:
                # Envoi API en arrière-plan
                executor.submit(send_to_api_async, transcript, agi_env, nature, organisme, theme)
                message = RECORD_SUCCESS_MESSAGE
        else:
            message = TRANSFER_AGENT_MESSAGE
            return False, None, None, None
        
        # TTS rapide
        tts_file = f"{AUDIO_DIR}/tts_response_{thread_id}.wav"
        audio_files.append(tts_file)
        
        if create_tts_fast(message, tts_file) and keep_alive(conn):
            agi_command(conn, f"stream file {tts_file.replace('.wav', '')} \"\"")
        
        return True, nature, organisme, theme
        
    except Exception as e:
        logging.error(f"Erreur classification rapide: {str(e)}")
        return False, None, None, None

def send_to_api_async(transcription, agi_env, nature, organisme, theme):
    """Envoi API asynchrone"""
    try:
        data = {
            'message': transcription,
            'telephone': agi_env.get('agi_callerid', 'inconnu'),
            'pays': 'Mali',
            'localisation_faits': 'Abidjan',
            'nom_et_prenoms': agi_env.get('agi_calleridname', 'inconnu'),
            'nature': nature,
            'organisme': organisme,
            'theme': theme if theme else ''
        }
        
        response = requests.post(API_URL, data=data, timeout=API_TIMEOUT)
        logging.info(f"API response: {response.status_code}")
        return True
    except Exception as e:
        logging.error(f"Erreur API async: {str(e)}")
        return False

def cleanup_audio_files(audio_files):
    """Nettoyage rapide des fichiers"""
    for file in audio_files:
        try:
            if os.path.exists(file):
                os.remove(file)
        except:
            pass

def handle_agi_optimized(conn):
    """Version ultra-optimisée du traitement AGI"""
    agi_env = agi_read_vars(conn)
    logging.info("Nouvel appel AGI optimisé")
    
    audio_files = []
    thread_id = threading.get_ident()
    transformer = OptimizedGrammaticalTransformer()
    
    try:
        # Message de bienvenue rapide
        welcome_file = f"{AUDIO_DIR}/tts_welcome_{thread_id}.wav"
        audio_files.append(welcome_file)
        
        if create_tts_fast(WELCOME_MESSAGE, welcome_file) and keep_alive(conn):
            agi_command(conn, f"stream file {welcome_file.replace('.wav', '')} \"\"")
        
        # Enregistrement et traitement ultra-rapide
        final_audio = f"{AUDIO_DIR}/caller_response_{thread_id}.wav"
        audio_files.append(final_audio)
        
        # Pas de bip pour gagner du temps
        if not record_audio_optimized(conn, final_audio.replace('.wav', ''), timeout=MAX_RECORDING_DURATION):
            return
        
        # Transcription ultra-rapide
        transcript_queue = queue.Queue()
        future = executor.submit(transcribe_audio_fast, final_audio, transcript_queue)
        
        try:
            future.result(timeout=3)
            transcript, _ = transcript_queue.get(timeout=1)
            
            if transcript.strip():
                # Confirmation rapide
                reformulated_text = transformer.create_confirmation_message(transcript)
                confirmation_result = get_user_confirmation_fast(conn, reformulated_text, audio_files, thread_id)
                
                if confirmation_result:
                    # Classification et réponse rapides
                    success, nature, organisme, theme = handle_classification_and_response_fast(
                        conn, transcript, audio_files, thread_id, agi_env
                    )
                    
                    if success:
                        # Message de fin rapide
                        current_hour = datetime.now().hour
                        time_of_day = "journée" if 6 <= current_hour < 18 else "soirée"
                        
                        farewell_file = f"{AUDIO_DIR}/tts_farewell_{thread_id}.wav"
                        audio_files.append(farewell_file)
                        farewell_message = FAREWELL_MESSAGE.format(time_of_day=time_of_day)
                        
                        if create_tts_fast(farewell_message, farewell_file) and keep_alive(conn):
                            agi_command(conn, f"stream file {farewell_file.replace('.wav', '')} \"\"")
                else:
                    # Redemander rapidement
                    repeat_file = f"{AUDIO_DIR}/tts_repeat_{thread_id}.wav"
                    audio_files.append(repeat_file)
                    
                    if create_tts_fast(PLEASE_REPEAT, repeat_file) and keep_alive(conn):
                        agi_command(conn, f"stream file {repeat_file.replace('.wav', '')} \"\"")
            
        except (concurrent.futures.TimeoutError, queue.Empty):
            # Timeout - demander de répéter
            repeat_file = f"{AUDIO_DIR}/tts_repeat_{thread_id}.wav"
            audio_files.append(repeat_file)
            
            if create_tts_fast(PLEASE_REPEAT, repeat_file) and keep_alive(conn):
                agi_command(conn, f"stream file {repeat_file.replace('.wav', '')} \"\"")
    
    except Exception as e:
        logging.error(f"Erreur AGI optimisé: {str(e)}")
    finally:
        cleanup_audio_files(audio_files)
        try:
            agi_command(conn, "hangup")
        except:
            pass

def agi_server():
    HOST = '0.0.0.0'
    PORT = 4573
    
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind((HOST, PORT))
        s.listen()
        
        print(f"FastAGI server OPTIMISÉ en écoute sur {HOST}:{PORT}")
        print("Optimisations activées:")
        print(f"  Whisper TINY (au lieu de medium)")
        print(f"  VAD mode agressif (3)")
        print(f"  Timeouts réduits")
        print(f"  Messages raccourcis")
        print(f"  Parallélisation maximale")
        print("En attente d'appels...")
        
        while True:
            try:
                conn, addr = s.accept()
                logging.info(f"Connexion AGI optimisée depuis {addr}")
                threading.Thread(target=handle_agi_optimized, args=(conn,)).start()
            except KeyboardInterrupt:
                break
            except Exception as e:
                logging.error(f"Erreur serveur: {str(e)}")

if __name__ == "__main__":
    agi_server()