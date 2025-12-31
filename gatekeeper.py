"""
Gatekeeper - Point d'entree securise pour le cluster MySQL.

Le Gatekeeper est le seul composant expose a internet. Il:
- Recoit toutes les requetes des utilisateurs
- Valide l'authentification et l'autorisation
- Verifie que les requetes sont securitaires
- Transfère les requetes valides au Proxy (Trusted Host)
"""

from flask import Flask, request, jsonify
import requests
import re
import json

app = Flask(__name__)

# Configuration (sera mise a jour au demarrage)
CONFIG = {
    'proxy_ip': None,
    'proxy_port': 5000,
    'api_key': 'secret_api_key_123'  # Cle API simple pour l'authentification
}

# Patterns de requetes dangereuses a bloquer
DANGEROUS_PATTERNS = [
    r'\bDROP\s+TABLE\b',
    r'\bDROP\s+DATABASE\b',
    r'\bDELETE\s+FROM\s+\w+\s*;?\s*$',  # DELETE sans WHERE
    r'\bTRUNCATE\b',
    r'\bALTER\s+USER\b',
    r'\bGRANT\b',
    r'\bREVOKE\b',
    r'--',  # Commentaires SQL (injection)
    r'/\*',  # Commentaires multi-lignes
    r'\bUNION\b.*\bSELECT\b',  # Injection UNION
    r'\bEXEC\b',
    r'\bEXECUTE\b',
    r'\bSLEEP\s*\(',  # Attaque par temps
    r'\bBENCHMARK\s*\(',
]


def validate_api_key(api_key):
    """
    Verifie si la cle API est valide.
    """
    return api_key == CONFIG['api_key']


def is_query_safe(query):
    """
    Verifie si une requete SQL est securitaire.
    Retourne (True, None) si securitaire, (False, raison) sinon.
    """
    query_upper = query.upper()

    for pattern in DANGEROUS_PATTERNS:
        if re.search(pattern, query_upper, re.IGNORECASE):
            return False, f"Requete bloquee: pattern dangereux detecte ({pattern})"

    # Verifier la longueur de la requete
    if len(query) > 10000:
        return False, "Requete trop longue"

    return True, None


def forward_to_proxy(query):
    """
    Transfère une requete au Proxy (Trusted Host).
    """
    proxy_url = f"http://{CONFIG['proxy_ip']}:{CONFIG['proxy_port']}/query"

    try:
        response = requests.post(
            proxy_url,
            json={'query': query},
            timeout=30
        )
        return response.json()
    except requests.exceptions.RequestException as e:
        return {'success': False, 'error': f'Erreur de connexion au proxy: {str(e)}'}


@app.route('/query', methods=['POST'])
def handle_query():
    """
    Endpoint principal pour recevoir les requetes des utilisateurs.
    """
    # Verifier l'authentification
    api_key = request.headers.get('X-API-Key')
    if not api_key or not validate_api_key(api_key):
        return jsonify({'success': False, 'error': 'Authentification invalide'}), 401

    # Extraire la requete
    data = request.get_json()
    if not data or 'query' not in data:
        return jsonify({'success': False, 'error': 'Requete manquante'}), 400

    query = data['query']

    # Valider la securite de la requete
    is_safe, reason = is_query_safe(query)
    if not is_safe:
        return jsonify({'success': False, 'error': reason}), 403

    # Transférer au proxy
    result = forward_to_proxy(query)

    return jsonify(result)


@app.route('/strategy', methods=['POST'])
def set_strategy():
    """
    Endpoint pour changer la strategie du proxy via le gatekeeper.
    """
    # Verifier l'authentification
    api_key = request.headers.get('X-API-Key')
    if not api_key or not validate_api_key(api_key):
        return jsonify({'success': False, 'error': 'Authentification invalide'}), 401

    data = request.get_json()
    if not data or 'strategy' not in data:
        return jsonify({'success': False, 'error': 'Strategie manquante'}), 400

    strategy = data['strategy']
    if strategy not in ['direct_hit', 'random', 'customized']:
        return jsonify({'success': False, 'error': 'Strategie invalide'}), 400

    # Transférer au proxy
    proxy_url = f"http://{CONFIG['proxy_ip']}:{CONFIG['proxy_port']}/strategy"
    try:
        response = requests.post(proxy_url, json={'strategy': strategy}, timeout=10)
        return jsonify(response.json())
    except requests.exceptions.RequestException as e:
        return jsonify({'success': False, 'error': str(e)}), 500


@app.route('/health', methods=['GET'])
def health_check():
    """
    Endpoint de verification de sante.
    """
    # Verifier la connexion au proxy
    proxy_status = 'unknown'
    try:
        proxy_url = f"http://{CONFIG['proxy_ip']}:{CONFIG['proxy_port']}/health"
        response = requests.get(proxy_url, timeout=5)
        if response.status_code == 200:
            proxy_status = 'connected'
    except:
        proxy_status = 'disconnected'

    return jsonify({
        'status': 'ok',
        'proxy_status': proxy_status
    })


@app.route('/config', methods=['POST'])
def update_config():
    """
    Endpoint pour mettre a jour la configuration.
    (Accessible uniquement en local pour la securite)
    """
    if request.remote_addr not in ['127.0.0.1', 'localhost']:
        return jsonify({'success': False, 'error': 'Acces refuse'}), 403

    data = request.get_json()
    if 'proxy_ip' in data:
        CONFIG['proxy_ip'] = data['proxy_ip']
    if 'proxy_port' in data:
        CONFIG['proxy_port'] = data['proxy_port']
    if 'api_key' in data:
        CONFIG['api_key'] = data['api_key']

    return jsonify({'success': True})


if __name__ == '__main__':
    import sys

    # Charger la config depuis les arguments ou un fichier
    if len(sys.argv) > 1:
        config_file = sys.argv[1]
        with open(config_file, 'r') as f:
            config_data = json.load(f)
            CONFIG.update(config_data)

    # Port par defaut (peut etre override par config)
    port = CONFIG.get('gatekeeper_port', 8080)

    print(f"Demarrage du Gatekeeper sur le port {port}")
    print(f"Proxy configure: {CONFIG['proxy_ip']}:{CONFIG['proxy_port']}")

    app.run(host='0.0.0.0', port=port)
