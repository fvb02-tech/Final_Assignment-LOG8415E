"""
Module pour deployer les applications Proxy et Gatekeeper sur les instances EC2.
"""

import paramiko
import json
import time
from config import MYSQL_USER, MYSQL_PASSWORD, PROXY_PORT


def get_ssh_client(ip_address, key_path, max_retries=5):
    """
    Cree une connexion SSH vers une instance EC2 avec retry.
    """
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())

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


def run_command(ssh_client, command, print_output=True):
    """
    Execute une commande via SSH.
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

    return output, error


def upload_file(ssh_client, local_path, remote_path):
    """
    Televerse un fichier via SFTP.
    """
    sftp = ssh_client.open_sftp()
    sftp.put(local_path, remote_path)
    sftp.close()


def upload_string_as_file(ssh_client, content, remote_path):
    """
    Cree un fichier sur l'instance avec le contenu specifie.
    """
    sftp = ssh_client.open_sftp()
    with sftp.file(remote_path, 'w') as f:
        f.write(content)
    sftp.close()


def deploy_proxy(proxy_ip, key_path, manager_ip, worker_ips):
    """
    Deploie l'application Proxy sur l'instance.
    """
    print(f"\n=== Deploiement du Proxy sur {proxy_ip} ===")

    ssh = get_ssh_client(proxy_ip, key_path)

    # Installer les dependances
    print("Installation des dependances...")
    run_command(ssh, "sudo apt-get update -y")
    run_command(ssh, "sudo apt-get install -y python3-pip python3-venv iputils-ping")
    run_command(ssh, "pip3 install flask pymysql requests")

    # Telecharger le code du proxy
    print("Telechargement du code...")
    upload_file(ssh, 'proxy.py', '/home/ubuntu/proxy.py')

    # Creer le fichier de configuration
    config = {
        'manager_ip': manager_ip,
        'worker_ips': worker_ips,
        'mysql_user': MYSQL_USER,
        'mysql_password': MYSQL_PASSWORD,
        'strategy': 'random'
    }
    config_json = json.dumps(config)
    upload_string_as_file(ssh, config_json, '/home/ubuntu/proxy_config.json')

    # Creer un service systemd pour le proxy
    service_content = """[Unit]
Description=MySQL Proxy Service
After=network.target

[Service]
User=ubuntu
WorkingDirectory=/home/ubuntu
Environment="PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin:/home/ubuntu/.local/bin"
Environment="PYTHONPATH=/home/ubuntu/.local/lib/python3.10/site-packages"
ExecStart=/usr/bin/python3 /home/ubuntu/proxy.py /home/ubuntu/proxy_config.json
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
"""
    upload_string_as_file(ssh, service_content, '/tmp/proxy.service')
    run_command(ssh, "sudo mv /tmp/proxy.service /etc/systemd/system/proxy.service")

    # Demarrer le service
    print("Demarrage du service Proxy...")
    run_command(ssh, "sudo systemctl daemon-reload")
    run_command(ssh, "sudo systemctl enable proxy")
    run_command(ssh, "sudo systemctl start proxy")

    # Verifier le statut
    run_command(ssh, "sudo systemctl status proxy")

    ssh.close()
    print("Proxy deploye avec succes!")


def deploy_gatekeeper(gatekeeper_ip, key_path, proxy_private_ip):
    """
    Deploie l'application Gatekeeper sur l'instance.
    """
    print(f"\n=== Deploiement du Gatekeeper sur {gatekeeper_ip} ===")

    ssh = get_ssh_client(gatekeeper_ip, key_path)
    app_dir = "/opt/gatekeeper"
    log_file = "/var/log/gatekeeper.log"

    # Installer les dependances
    print("Installation des dependances...")
    run_command(ssh, "sudo apt-get update -y")
    run_command(ssh, "sudo apt-get install -y python3-pip python3-venv")
    run_command(ssh, "sudo pip3 install flask requests")

    # Creer l'utilisateur et le dossier de service
    run_command(
        ssh,
        f"if ! id -u gatekeeper >/dev/null 2>&1; then "
        f"sudo useradd --system --create-home --home {app_dir} --shell /usr/sbin/nologin gatekeeper; fi"
    )
    run_command(ssh, f"sudo mkdir -p {app_dir}")

    # Telecharger le code du gatekeeper
    print("Telechargement du code...")
    upload_file(ssh, 'gatekeeper.py', '/tmp/gatekeeper.py')

    # Creer le fichier de configuration
    from config import GATEKEEPER_PORT
    config = {
        'proxy_ip': proxy_private_ip,
        'proxy_port': PROXY_PORT,
        'api_key': 'secret_api_key_123',
        'gatekeeper_port': GATEKEEPER_PORT
    }
    config_json = json.dumps(config)
    upload_string_as_file(ssh, config_json, '/tmp/gatekeeper_config.json')

    # Deplacer le code et la config dans le dossier dedie
    run_command(ssh, f"sudo mv /tmp/gatekeeper.py {app_dir}/gatekeeper.py")
    run_command(ssh, f"sudo mv /tmp/gatekeeper_config.json {app_dir}/gatekeeper_config.json")
    run_command(ssh, f"sudo chown -R gatekeeper:gatekeeper {app_dir}")
    run_command(ssh, f"sudo chmod 750 {app_dir}")

    # Prepararer le fichier de log
    run_command(ssh, f"sudo touch {log_file}")
    run_command(ssh, f"sudo chown gatekeeper:gatekeeper {log_file}")
    run_command(ssh, f"sudo chmod 640 {log_file}")

    # Creer un service systemd pour le gatekeeper
    service_content = """[Unit]
Description=MySQL Gatekeeper Service
After=network.target

[Service]
User=gatekeeper
Group=gatekeeper
WorkingDirectory=/opt/gatekeeper
Environment="PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
ExecStart=/usr/bin/python3 /opt/gatekeeper/gatekeeper.py /opt/gatekeeper/gatekeeper_config.json
Restart=always
RestartSec=5
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ProtectHome=true
ProtectKernelTunables=true
ProtectControlGroups=true
ReadWritePaths=/opt/gatekeeper /var/log/gatekeeper.log
CapabilityBoundingSet=CAP_NET_BIND_SERVICE
AmbientCapabilities=CAP_NET_BIND_SERVICE
SystemCallErrorNumber=EPERM
RestrictAddressFamilies=AF_INET AF_INET6 AF_UNIX
UMask=027
StandardOutput=append:/var/log/gatekeeper.log
StandardError=append:/var/log/gatekeeper.log

[Install]
WantedBy=multi-user.target
"""
    upload_string_as_file(ssh, service_content, '/tmp/gatekeeper.service')
    run_command(ssh, "sudo mv /tmp/gatekeeper.service /etc/systemd/system/gatekeeper.service")

    # Demarrer le service
    print("Demarrage du service Gatekeeper...")
    run_command(ssh, "sudo systemctl daemon-reload")
    run_command(ssh, "sudo systemctl enable gatekeeper")
    run_command(ssh, "sudo systemctl start gatekeeper")

    # Verifier le statut
    run_command(ssh, "sudo systemctl status gatekeeper")

    ssh.close()
    print("Gatekeeper deploye avec succes!")


def setup_proxy_security(proxy_ip, key_path, gatekeeper_ip):
    """
    Configure les regles de securite supplementaires sur le Proxy.
    Le Proxy ne doit accepter que les connexions du Gatekeeper.
    """
    print(f"\n=== Configuration de la securite sur le Proxy ===")

    ssh = get_ssh_client(proxy_ip, key_path)

    # Configurer iptables pour n'accepter que le trafic du Gatekeeper
    # Note: On laisse SSH ouvert pour l'administration
    commands = [
        # Flush les regles existantes
        "sudo iptables -F",
        # Accepter le trafic localhost
        "sudo iptables -A INPUT -i lo -j ACCEPT",
        # Accepter les connexions etablies
        "sudo iptables -A INPUT -m state --state ESTABLISHED,RELATED -j ACCEPT",
        # Accepter SSH depuis le VPC
        "sudo iptables -A INPUT -p tcp --dport 22 -s 10.0.0.0/16 -j ACCEPT",
        # Accepter le port du proxy SEULEMENT depuis le Gatekeeper
        f"sudo iptables -A INPUT -p tcp --dport {PROXY_PORT} -s {gatekeeper_ip} -j ACCEPT",
        # Rejeter tout le reste sur le port du proxy
        f"sudo iptables -A INPUT -p tcp --dport {PROXY_PORT} -j DROP",
        # Sauvegarder les regles
        "sudo apt-get install -y iptables-persistent",
        "sudo netfilter-persistent save"
    ]

    for cmd in commands:
        run_command(ssh, cmd, print_output=False)

    print("Regles de securite configurees.")
    ssh.close()


def deploy_applications(infrastructure, key_path):
    """
    Deploie toutes les applications sur l'infrastructure.
    """
    mysql_info = infrastructure['mysql']
    proxy_info = infrastructure['proxy']
    gatekeeper_info = infrastructure['gatekeeper']

    # Deployer le Proxy
    deploy_proxy(
        proxy_info['public_ip'],
        key_path,
        mysql_info['manager_ip'],
        mysql_info['worker_ips']
    )

    # Deployer le Gatekeeper
    deploy_gatekeeper(
        gatekeeper_info['public_ip'],
        key_path,
        proxy_info['private_ip']
    )

    # Configurer la securite du Proxy
    setup_proxy_security(
        proxy_info['public_ip'],
        key_path,
        gatekeeper_info['private_ip']
    )

    print("\n=== Deploiement des applications termine ===")


if __name__ == "__main__":
    print("Ce module doit etre importe depuis main.py")
