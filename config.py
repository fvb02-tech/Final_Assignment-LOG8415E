"""
Configuration pour le projet MySQL Cluster avec Proxy et Gatekeeper.
Contient toutes les constantes et parametres du deploiement.
"""

import os

# Region AWS
AWS_REGION = "us-east-1"

# Types d'instances
MYSQL_INSTANCE_TYPE = "t2.micro"
PROXY_INSTANCE_TYPE = "t2.large"
GATEKEEPER_INSTANCE_TYPE = "t2.large"

# AMI Ubuntu 22.04 LTS (us-east-1)
UBUNTU_AMI = "ami-0c7217cdde317cfec"

# Nom de la cle SSH
KEY_NAME = "mysql-cluster-key"

SSH_KEY_PATH = os.getenv("SSH_KEY_PATH", "")

# Credentials MySQL
MYSQL_USER = "admin"
MYSQL_PASSWORD = "securepassword123"
MYSQL_ROOT_PASSWORD = "rootpassword123"

# Ports
MYSQL_PORT = 3306
PROXY_PORT = 5000
GATEKEEPER_PORT = 8080

# Nombre de workers MySQL
NUM_WORKERS = 2

# Tags pour identifier les ressources
PROJECT_TAG = "LOG8415E-Final"

# Chemins des fichiers de setup
SETUP_MYSQL_SCRIPT = "setup_mysql.sh"
SETUP_MANAGER_SCRIPT = "setup_manager.sh"
SETUP_WORKER_SCRIPT = "setup_worker.sh"

# Benchmark
NUM_READ_REQUESTS = 1000
NUM_WRITE_REQUESTS = 1000
