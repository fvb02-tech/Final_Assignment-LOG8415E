#!/bin/bash
# Script pour installer MySQL et la base de donnees Sakila
# Ce script est execute sur toutes les instances MySQL

set -e

MYSQL_ROOT_PASSWORD=$1
MYSQL_USER=$2
MYSQL_PASSWORD=$3

echo "=== Installation de MySQL Server ==="

# Mise a jour du systeme
sudo apt-get update -y

# Installation de MySQL sans interaction
sudo debconf-set-selections <<< "mysql-server mysql-server/root_password password $MYSQL_ROOT_PASSWORD"
sudo debconf-set-selections <<< "mysql-server mysql-server/root_password_again password $MYSQL_ROOT_PASSWORD"

sudo apt-get install -y mysql-server

# Demarrer MySQL
sudo systemctl start mysql
sudo systemctl enable mysql

echo "=== Configuration de MySQL ==="

# Configuration de base de MySQL
sudo mysql -u root -p"$MYSQL_ROOT_PASSWORD" <<EOF
CREATE USER IF NOT EXISTS '$MYSQL_USER'@'%' IDENTIFIED BY '$MYSQL_PASSWORD';
GRANT ALL PRIVILEGES ON *.* TO '$MYSQL_USER'@'%' WITH GRANT OPTION;
FLUSH PRIVILEGES;
EOF

# Permettre les connexions distantes
sudo sed -i 's/bind-address.*/bind-address = 0.0.0.0/' /etc/mysql/mysql.conf.d/mysqld.cnf

sudo systemctl restart mysql

echo "=== Installation de Sakila ==="

# Telecharger Sakila
cd /tmp
wget https://downloads.mysql.com/docs/sakila-db.tar.gz
tar -xzf sakila-db.tar.gz

# Importer la base de donnees
sudo mysql -u root -p"$MYSQL_ROOT_PASSWORD" < /tmp/sakila-db/sakila-schema.sql
sudo mysql -u root -p"$MYSQL_ROOT_PASSWORD" < /tmp/sakila-db/sakila-data.sql

echo "=== Installation de sysbench ==="
sudo apt-get install -y sysbench

echo "=== Verification de l'installation ==="
sudo mysql -u root -p"$MYSQL_ROOT_PASSWORD" -e "SHOW DATABASES;"

echo "=== Installation terminee ==="
