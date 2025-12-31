"""
Module pour deployer et configurer MySQL sur les instances EC2.
Utilise paramiko pour executer les commandes via SSH et executer sysbench
sur chaque noeud (manager + workers) afin de valider les performances.
"""

import os
import re
import paramiko
import time
from config import MYSQL_ROOT_PASSWORD, MYSQL_USER, MYSQL_PASSWORD


def get_ssh_client(ip_address, key_path, max_retries=5):
    """
    Cree une connexion SSH vers une instance EC2 avec retry.
    """
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())

    # Charger la cle privee
    key = paramiko.RSAKey.from_private_key_file(key_path)

    # Essayer de se connecter avec retry
    for attempt in range(max_retries):
        try:
            client.connect(
                hostname=ip_address,
                username='ubuntu',
                pkey=key,
                timeout=30
            )
            return client
        except Exception as e:
            if attempt < max_retries - 1:
                print(f"  Tentative {attempt + 1}/{max_retries} echouee, nouvelle tentative dans 10s...")
                time.sleep(10)
            else:
                print(f"\nERREUR: {e}")
                raise

    return client


def run_command(ssh_client, command, print_output=True, return_status=False):
    """
    Execute une commande via SSH et retourne le resultat.
    """
    # Ne pas utiliser get_pty pour eviter les blocages
    stdin, stdout, stderr = ssh_client.exec_command(command)

    # Attendre la fin de la commande
    exit_status = stdout.channel.recv_exit_status()

    output = stdout.read().decode('utf-8')
    error = stderr.read().decode('utf-8')

    if print_output and output:
        print(output)
    if error and print_output:
        print(f"Erreur: {error}")

    if return_status:
        return output, error, exit_status
    return output, error


def upload_file(ssh_client, local_path, remote_path):
    """
    Televerse un fichier vers l'instance via SFTP.
    """
    sftp = ssh_client.open_sftp()
    sftp.put(local_path, remote_path)
    sftp.close()


def setup_mysql_instance(ip_address, key_path):
    """
    Installe MySQL et Sakila sur une instance.
    """
    print(f"\n=== Setup MySQL sur {ip_address} ===")

    ssh = get_ssh_client(ip_address, key_path)

    # Telecharger le script
    upload_file(ssh, 'setup_mysql.sh', '/tmp/setup_mysql.sh')

    # Rendre executable et executer
    run_command(ssh, 'chmod +x /tmp/setup_mysql.sh')
    run_command(ssh, f'/tmp/setup_mysql.sh {MYSQL_ROOT_PASSWORD} {MYSQL_USER} {MYSQL_PASSWORD}')

    ssh.close()


def setup_manager(ip_address, key_path, server_id=1):
    """
    Configure le manager MySQL pour la replication.
    Retourne le fichier binlog et la position.
    """
    print(f"\n=== Configuration du Manager sur {ip_address} ===")

    ssh = get_ssh_client(ip_address, key_path)

    # Telecharger et executer le script
    upload_file(ssh, 'setup_manager.sh', '/tmp/setup_manager.sh')
    run_command(ssh, 'chmod +x /tmp/setup_manager.sh')
    run_command(ssh, f'/tmp/setup_manager.sh {MYSQL_ROOT_PASSWORD} {server_id}')

    # Recuperer le statut du binlog
    output, _ = run_command(ssh, f"sudo mysql -u root -p'{MYSQL_ROOT_PASSWORD}' -e 'SHOW MASTER STATUS\\G'")

    # Parser le resultat pour extraire File et Position
    binlog_file = ""
    binlog_pos = ""
    for line in output.split('\n'):
        if 'File:' in line:
            binlog_file = line.split(':')[1].strip()
        if 'Position:' in line:
            binlog_pos = line.split(':')[1].strip()

    ssh.close()

    print(f"Binlog File: {binlog_file}, Position: {binlog_pos}")
    return binlog_file, binlog_pos


def setup_worker(ip_address, key_path, server_id, manager_private_ip,
                 binlog_file, binlog_pos):
    """
    Configure un worker MySQL pour la replication.
    """
    print(f"\n=== Configuration du Worker sur {ip_address} ===")

    ssh = get_ssh_client(ip_address, key_path)

    # Telecharger et executer le script
    upload_file(ssh, 'setup_worker.sh', '/tmp/setup_worker.sh')
    run_command(ssh, 'chmod +x /tmp/setup_worker.sh')
    run_command(ssh, f'/tmp/setup_worker.sh {MYSQL_ROOT_PASSWORD} {server_id} {manager_private_ip} {binlog_file} {binlog_pos}')

    ssh.close()


def parse_sysbench_metrics(raw_output):
    """
    Extrait quelques metriques clefs de la sortie sysbench.
    """
    metrics = {}
    for line in raw_output.splitlines():
        stripped = line.strip()
        if stripped.startswith("transactions:"):
            tps_match = re.search(r"\(([\d\\.]+) per sec", stripped)
            if tps_match:
                try:
                    metrics['tps'] = float(tps_match.group(1))
                except ValueError:
                    pass
        elif stripped.startswith("avg:"):
            try:
                metrics['latency_avg_ms'] = float(stripped.split()[1])
            except (IndexError, ValueError):
                pass
        elif stripped.startswith("95th percentile:"):
            try:
                metrics['latency_p95_ms'] = float(stripped.split()[2])
            except (IndexError, ValueError):
                pass
    return metrics


def run_sysbench_on_node(ip_address, key_path, label, results_dir="results/sysbench"):
    """
    Execute sysbench sur une instance (manager ou worker) et sauvegarde la sortie.
    """
    print(f"\n=== Sysbench sur {label} ({ip_address}) ===")
    os.makedirs(results_dir, exist_ok=True)

    ssh = get_ssh_client(ip_address, key_path)

    # S'assurer que sysbench est present (idempotent)
    run_command(ssh, "sudo apt-get update -y", print_output=False)
    run_command(ssh, "sudo apt-get install -y sysbench", print_output=False)

    # Preparer les tables de test sysbench
    sysbench_base = (
        f"sudo sysbench /usr/share/sysbench/oltp_read_only.lua "
        f"--mysql-host=127.0.0.1 --mysql-db=sakila "
        f"--mysql-user={MYSQL_USER} --mysql-password={MYSQL_PASSWORD} "
        f"--threads=4 --time=30 --report-interval=10"
    )

    print(f"Preparation de sysbench sur {label}...")
    run_command(ssh, f"{sysbench_base} prepare", print_output=False)

    # Executer le benchmark
    sysbench_cmd = f"{sysbench_base} run"
    output, error, status = run_command(
        ssh,
        sysbench_cmd,
        print_output=False,
        return_status=True
    )

    # Nettoyer les tables de test
    run_command(ssh, f"{sysbench_base} cleanup", print_output=False)
    ssh.close()

    combined_output = output
    if error:
        combined_output += f"\nSTDERR:\n{error}"

    metrics = parse_sysbench_metrics(combined_output)
    result_file = os.path.join(results_dir, f"{label}.txt")
    with open(result_file, "w") as f:
        f.write(f"Sysbench resultats pour {label} ({ip_address})\n")
        f.write(f"Commande: {sysbench_cmd}\n")
        if metrics:
            f.write("\nMetriques clefs:\n")
            if 'tps' in metrics:
                f.write(f"- Transactions/s: {metrics['tps']}\n")
            if 'latency_avg_ms' in metrics:
                f.write(f"- Latence moyenne (ms): {metrics['latency_avg_ms']}\n")
            if 'latency_p95_ms' in metrics:
                f.write(f"- Latence p95 (ms): {metrics['latency_p95_ms']}\n")
        f.write("\n--- Sortie brute sysbench ---\n")
        f.write(combined_output)

    if status != 0:
        raise RuntimeError(f"Sysbench a echoue sur {label} (IP {ip_address}). Details dans {result_file}.")

    print(f"Resultats sysbench sauvegardes dans {result_file}")
    return metrics


def run_cluster_sysbench(manager_ip, worker_public_ips, key_path):
    """
    Execute sysbench sur tous les noeuds et retourne un dictionnaire de metriques.
    """
    results = {}
    results['manager'] = run_sysbench_on_node(manager_ip, key_path, "manager")

    for idx, worker_ip in enumerate(worker_public_ips):
        label = f"worker{idx + 1}"
        results[label] = run_sysbench_on_node(worker_ip, key_path, label)

    return results


def deploy_mysql_cluster(infrastructure, key_path):
    """
    Deploie et configure le cluster MySQL complet.
    """
    mysql_info = infrastructure['mysql']

    manager_public_ip = mysql_info['manager_public_ip']
    manager_private_ip = mysql_info['manager_ip']
    worker_public_ips = mysql_info['worker_public_ips']
    worker_private_ips = mysql_info['worker_ips']

    # 1. Installer MySQL sur toutes les instances
    print("\n===== Installation de MySQL sur toutes les instances =====")

    # Manager
    setup_mysql_instance(manager_public_ip, key_path)

    # Workers
    for worker_ip in worker_public_ips:
        setup_mysql_instance(worker_ip, key_path)

    # 2. Configurer le manager
    print("\n===== Configuration du Manager =====")
    binlog_file, binlog_pos = setup_manager(manager_public_ip, key_path, server_id=1)

    # 3. Configurer les workers
    print("\n===== Configuration des Workers =====")
    for i, worker_ip in enumerate(worker_public_ips):
        setup_worker(
            worker_ip,
            key_path,
            server_id=i+2,  # server_id 2, 3, ...
            manager_private_ip=manager_private_ip,
            binlog_file=binlog_file,
            binlog_pos=binlog_pos
        )

    # 4. Verifier avec sysbench sur tous les noeuds
    print("\n===== Verification avec Sysbench (manager + workers) =====")
    sysbench_results = run_cluster_sysbench(manager_public_ip, worker_public_ips, key_path)

    print("\n===== Deploiement MySQL termine =====")
    return sysbench_results


if __name__ == "__main__":
    # Test standalone
    print("Ce module doit etre importe depuis main.py")
