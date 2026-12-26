import os
from pathlib import Path

import certifi

# Sans ceci, Python sur Android refuse les téléchargements HTTPS
os.environ['SSL_CERT_FILE'] = certifi.where()

import robot

# Coupons enregistrés hors du dossier de l'appli (conservés aux mises à jour)
prive = os.environ.get('ANDROID_PRIVATE')
if prive:
    robot.COUPON_FILE = Path(prive) / 'coupons_v4.json'

# L'appli affiche déjà la page : ne pas ouvrir de navigateur
robot.webbrowser.open = lambda *a, **k: None

robot.main()
