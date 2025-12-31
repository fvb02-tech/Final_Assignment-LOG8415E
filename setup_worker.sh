#!/bin/bash
# Script pour configurer un Worker MySQL (replica)
# Execute apres setup_mysql.sh

set -e

MYSQL_ROOT_PASSWORD=$1
SERVER_ID=$2
MANAGER_IP=$3
BINLOG_FILE=$4
BINLOG_POS=$5

echo "=== Configuration du Worker pour la replication ==="

# Configurer MySQL pour etre un serveur replica
sudo bash -c "cat >> /etc/mysql/mysql.conf.d/mysqld.cnf" <<EOF

# Configuration pour la replication (Worker/Replica)
server-id = $SERVER_ID
relay-log = /var/log/mysql/mysql-relay-bin.log
read_only = 1
EOF

# Redemarrer MySQL pour appliquer les changements
sudo systemctl restart mysql

# Configurer la connexion au manager
sudo mysql -u root -p"$MYSQL_ROOT_PASSWORD" <<EOF
STOP REPLICA;
CHANGE REPLICATION SOURCE TO
    SOURCE_HOST='$MANAGER_IP',
    SOURCE_USER='replication_user',
    SOURCE_PASSWORD='replication_password',
    SOURCE_LOG_FILE='$BINLOG_FILE',
    SOURCE_LOG_POS=$BINLOG_POS;
START REPLICA;
EOF

# Verifier le statut de la replication
echo "=== Statut de la replication ==="
sudo mysql -u root -p"$MYSQL_ROOT_PASSWORD" -e "SHOW REPLICA STATUS\G"

echo "=== Configuration du Worker terminee ==="
