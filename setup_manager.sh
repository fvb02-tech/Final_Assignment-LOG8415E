#!/bin/bash
# Script pour configurer le MySQL Manager (source de replication)
# Execute apres setup_mysql.sh

set -e

MYSQL_ROOT_PASSWORD=$1
SERVER_ID=$2

echo "=== Configuration du Manager pour la replication ==="

# Configurer MySQL pour etre un serveur source (master)
sudo bash -c "cat >> /etc/mysql/mysql.conf.d/mysqld.cnf" <<EOF

# Configuration pour la replication (Manager/Source)
server-id = $SERVER_ID
log_bin = /var/log/mysql/mysql-bin.log
binlog_do_db = sakila
EOF

# Redemarrer MySQL pour appliquer les changements
sudo systemctl restart mysql

# Creer un utilisateur pour la replication avec mysql_native_password
sudo mysql -u root -p"$MYSQL_ROOT_PASSWORD" <<EOF
CREATE USER IF NOT EXISTS 'replication_user'@'%' IDENTIFIED WITH mysql_native_password BY 'replication_password';
GRANT REPLICATION SLAVE ON *.* TO 'replication_user'@'%';
FLUSH PRIVILEGES;
EOF

# Obtenir le statut du binlog pour les workers
echo "=== Statut du Manager ==="
sudo mysql -u root -p"$MYSQL_ROOT_PASSWORD" -e "SHOW MASTER STATUS\G"

echo "=== Configuration du Manager terminee ==="
