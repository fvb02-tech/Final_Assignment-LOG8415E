"""
Proxy (Trusted Host) - Route les requetes vers le cluster MySQL.

Le Proxy determine si une requete est READ ou WRITE et la route vers:
- Manager: pour les operations WRITE (INSERT, UPDATE, DELETE)
- Workers: pour les operations READ (SELECT)

Trois strategies de routage sont disponibles:
- direct_hit: envoie tout au manager
- random: selection aleatoire d'un worker pour les READ
- customized: selection du worker avec le meilleur ping
"""

from flask import Flask, request, jsonify
import pymysql
import random
import subprocess
import re
import json

app = Flask(__name__)

# Configuration (sera mise a jour au demarrage)
CONFIG = {
    'manager_ip': None,
    'worker_ips': [],
    'mysql_user': None,
    'mysql_password': None,
    'strategy': 'random'  # direct_hit, random, customized
}

# Mots-cles pour identifier les operations WRITE
WRITE_KEYWORDS = ['INSERT', 'UPDATE', 'DELETE', 'DROP', 'CREATE', 'ALTER', 'TRUNCATE']


def is_write_query(query):
    """
    Determine si une requete SQL est une operation d'ecriture.
    """
    query_upper = query.strip().upper()
    for keyword in WRITE_KEYWORDS:
        if query_upper.startswith(keyword):
            return True
    return False


def execute_query(host, query):
    """
    Execute une requete SQL sur un hote specifique.
    Retourne le resultat ou une erreur.
    """
    try:
        connection = pymysql.connect(
            host=host,
            user=CONFIG['mysql_user'],
            password=CONFIG['mysql_password'],
            database='sakila',
            cursorclass=pymysql.cursors.DictCursor
        )

        with connection:
            with connection.cursor() as cursor:
                cursor.execute(query)

                # Pour les SELECT, retourner les resultats
                if query.strip().upper().startswith('SELECT'):
                    result = cursor.fetchall()
                    return {'success': True, 'data': result, 'host': host}
                else:
                    # Pour les autres requetes, commit et retourner le nombre de lignes affectees
                    connection.commit()
                    return {'success': True, 'affected_rows': cursor.rowcount, 'host': host}

    except Exception as e:
        return {'success': False, 'error': str(e), 'host': host}


def ping_host(host):
    """
    Mesure le temps de ping vers un hote.
    Retourne le temps en millisecondes ou un grand nombre si echec.
    """
    try:
        output = subprocess.check_output(
            ['ping', '-c', '1', '-W', '1', host],
            stderr=subprocess.STDOUT
        ).decode('utf-8')

        # Extraire le temps du resultat
        match = re.search(r'time=(\d+\.?\d*)', output)
        if match:
            return float(match.group(1))
    except:
        pass

    return 9999.0  # Grande valeur si ping echoue


def select_worker_random():
    """
    Selectionne un worker au hasard.
    """
    if not CONFIG['worker_ips']:
        return CONFIG['manager_ip']
    return random.choice(CONFIG['worker_ips'])


def select_worker_customized():
    """
    Selectionne le worker avec le meilleur temps de reponse.
    """
    if not CONFIG['worker_ips']:
        return CONFIG['manager_ip']

    best_host = CONFIG['worker_ips'][0]
    best_time = ping_host(best_host)

    for worker in CONFIG['worker_ips'][1:]:
        ping_time = ping_host(worker)
        if ping_time < best_time:
            best_time = ping_time
            best_host = worker

    return best_host


def route_query(query):
    """
    Route une requete vers le bon serveur selon la strategie configuree.
    """
    strategy = CONFIG['strategy']

    # Strategie direct_hit: tout va au manager
    if strategy == 'direct_hit':
        return execute_query(CONFIG['manager_ip'], query)

    # Determiner si c'est une operation READ ou WRITE
    if is_write_query(query):
        # WRITE -> toujours vers le manager
        return execute_query(CONFIG['manager_ip'], query)
    else:
        # READ -> vers un worker selon la strategie
        if strategy == 'random':
            worker = select_worker_random()
        elif strategy == 'customized':
            worker = select_worker_customized()
        else:
            worker = select_worker_random()

        return execute_query(worker, query)


@app.route('/query', methods=['POST'])
def handle_query():
    """
    Endpoint pour recevoir les requetes SQL du Gatekeeper.
    """
    data = request.get_json()

    if not data or 'query' not in data:
        return jsonify({'success': False, 'error': 'Missing query'}), 400

    query = data['query']
    result = route_query(query)

    return jsonify(result)


@app.route('/config', methods=['POST'])
def update_config():
    """
    Endpoint pour mettre a jour la configuration du proxy.
    """
    data = request.get_json()

    if 'manager_ip' in data:
        CONFIG['manager_ip'] = data['manager_ip']
    if 'worker_ips' in data:
        CONFIG['worker_ips'] = data['worker_ips']
    if 'mysql_user' in data:
        CONFIG['mysql_user'] = data['mysql_user']
    if 'mysql_password' in data:
        CONFIG['mysql_password'] = data['mysql_password']
    if 'strategy' in data:
        CONFIG['strategy'] = data['strategy']

    return jsonify({'success': True, 'config': CONFIG})


@app.route('/strategy', methods=['POST'])
def set_strategy():
    """
    Endpoint pour changer la strategie de routage.
    """
    data = request.get_json()

    if 'strategy' not in data:
        return jsonify({'success': False, 'error': 'Missing strategy'}), 400

    strategy = data['strategy']
    if strategy not in ['direct_hit', 'random', 'customized']:
        return jsonify({'success': False, 'error': 'Invalid strategy'}), 400

    CONFIG['strategy'] = strategy
    return jsonify({'success': True, 'strategy': strategy})


@app.route('/health', methods=['GET'])
def health_check():
    """
    Endpoint de verification de sante.
    """
    return jsonify({'status': 'ok', 'strategy': CONFIG['strategy']})


if __name__ == '__main__':
    import sys

    # Charger la config depuis les arguments ou un fichier
    if len(sys.argv) > 1:
        config_file = sys.argv[1]
        with open(config_file, 'r') as f:
            config_data = json.load(f)
            CONFIG.update(config_data)

    print(f"Demarrage du Proxy avec la strategie: {CONFIG['strategy']}")
    print(f"Manager: {CONFIG['manager_ip']}")
    print(f"Workers: {CONFIG['worker_ips']}")

    app.run(host='0.0.0.0', port=5000)
