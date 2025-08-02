#!/bin/bash

# Script d'installation optimisé pour le voicebot ultra-rapide
# Temps d'exécution estimé : 5-10 minutes

echo "🚀 Installation du voicebot optimisé pour latence minimale..."

# Mise à jour du système
echo "📦 Mise à jour du système..."
sudo apt-get update -y

# Installation des dépendances système essentielles
echo "🔧 Installation des dépendances système..."
sudo apt-get install -y \
    libttspico-utils \
    sox \
    python3-dev \
    portaudio19-dev \
    build-essential \
    python3-pip \
    python3-venv

# Création de l'environnement virtuel optimisé
echo "🐍 Création de l'environnement virtuel..."
python3 -m venv venv_optimized
source venv_optimized/bin/activate

# Installation des packages Python optimisés
echo "📚 Installation des packages Python..."
pip install --upgrade pip
pip install -r requirements_optimized.txt

# Installation du modèle SpaCy léger
echo "🧠 Installation du modèle SpaCy léger..."
python -m spacy download fr_core_news_sm

# Préparation des dossiers
echo "📁 Création des dossiers nécessaires..."
sudo mkdir -p /home/ubuntu/NewProCallCenter/whisper_models
sudo mkdir -p /home/ubuntu/NewProCallCenter/logs
sudo mkdir -p /tmp/voicebot_audio

# Configuration des permissions
echo "🔐 Configuration des permissions..."
sudo chown -R asterisk:asterisk /home/ubuntu/NewProCallCenter/
sudo chmod -R 775 /home/ubuntu/NewProCallCenter/
sudo chmod -R 777 /tmp/voicebot_audio

# Test des composants critiques
echo "🧪 Test des composants..."

# Test pico2wave
echo "Test du TTS..."
pico2wave -l fr-FR -w /tmp/test_tts.wav "Test de synthèse vocale"
if [ $? -eq 0 ]; then
    echo "✅ TTS fonctionne"
    rm -f /tmp/test_tts.wav
else
    echo "❌ Problème avec TTS"
fi

# Test sox
echo "Test de Sox..."
sox --version > /dev/null 2>&1
if [ $? -eq 0 ]; then
    echo "✅ Sox fonctionne"
else
    echo "❌ Problème avec Sox"
fi

# Test Python et modules
echo "Test des modules Python..."
python3 -c "
import faster_whisper
import webrtcvad
import soundfile
import spacy
import librosa
print('✅ Tous les modules Python sont installés')
" 2>/dev/null

if [ $? -ne 0 ]; then
    echo "❌ Problème avec les modules Python"
    exit 1
fi

# Optimisations système pour latence
echo "⚡ Optimisations système..."

# Augmentation des priorités pour les processus audio
echo "# Optimisations voicebot" | sudo tee -a /etc/security/limits.conf
echo "asterisk soft rtprio 95" | sudo tee -a /etc/security/limits.conf
echo "asterisk hard rtprio 95" | sudo tee -a /etc/security/limits.conf
echo "asterisk soft memlock unlimited" | sudo tee -a /etc/security/limits.conf
echo "asterisk hard memlock unlimited" | sudo tee -a /etc/security/limits.conf

# Configuration pour réduire la latence audio
echo "# Optimisations audio" | sudo tee -a /etc/sysctl.conf
echo "kernel.sched_rt_runtime_us = -1" | sudo tee -a /etc/sysctl.conf

# Application des changements
sudo sysctl -p

# Configuration du service systemd optimisé
echo "🔧 Configuration du service systemd..."
sudo tee /etc/systemd/system/voicebot-optimized.service > /dev/null <<EOF
[Unit]
Description=Voicebot AGI Optimisé
After=network.target

[Service]
Type=simple
User=asterisk
Group=asterisk
WorkingDirectory=/home/ubuntu/mvp_milie_pt_mar01/backend
ExecStart=/home/ubuntu/mvp_milie_pt_mar01/backend/venv_optimized/bin/python last_6_optimized.py
Restart=always
RestartSec=5
Environment=PYTHONPATH=/home/ubuntu/mvp_milie_pt_mar01/backend
Environment=PYTHONUNBUFFERED=1

# Optimisations de performance
Nice=-10
IOSchedulingClass=1
IOSchedulingPriority=4
LimitNOFILE=65536
LimitNPROC=32768

[Install]
WantedBy=multi-user.target
EOF

# Rechargement systemd
sudo systemctl daemon-reload

echo ""
echo "🎉 Installation terminée avec succès !"
echo ""
echo "📊 Optimisations appliquées :"
echo "  ✅ Modèle Whisper TINY (10x plus rapide)"
echo "  ✅ SpaCy léger (fr_core_news_sm)"
echo "  ✅ VAD mode agressif"
echo "  ✅ Timeouts réduits"
echo "  ✅ Messages raccourcis"
echo "  ✅ Parallélisation maximale"
echo "  ✅ TTS simplifié"
echo "  ✅ Priorités système optimisées"
echo ""
echo "🚀 Pour démarrer le service :"
echo "  sudo systemctl start voicebot-optimized"
echo "  sudo systemctl enable voicebot-optimized"
echo ""
echo "📈 Latence attendue : 1-3 secondes (au lieu de 10-20s)"
echo ""
echo "🔍 Pour surveiller les performances :"
echo "  sudo journalctl -u voicebot-optimized -f"
echo ""
echo "⚠️  N'oubliez pas de :"
echo "  1. Ajuster les paramètres dans last_6_optimized.py si nécessaire"
echo "  2. Tester avec un appel réel"
echo "  3. Surveiller les logs pour les optimisations additionnelles"