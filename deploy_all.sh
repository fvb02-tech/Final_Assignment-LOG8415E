#!/bin/bash
#
# Script de deploiement complet automatise pour MySQL Cluster

set -euo pipefail  # Arreter en cas d'erreur

# Configuration
REGION="us-east-1"
PROJECT_TAG="LOG8415E-Final"
KEY_NAME="mysql-cluster-key"
KEY_FILE="${KEY_NAME}.pem"
UBUNTU_AMI="ami-0c7217cdde317cfec"  # Ubuntu 22.04 LTS us-east-1

# Types d'instances
MYSQL_INSTANCE_TYPE="t2.micro"
PROXY_INSTANCE_TYPE="t2.large"
GATEKEEPER_INSTANCE_TYPE="t2.large"

# Credentials MySQL
MYSQL_USER="admin"
MYSQL_PASSWORD="securepassword123"
MYSQL_ROOT_PASSWORD="rootpassword123"

# Couleurs pour l'affichage
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

# Variables globales
SKIP_CLEANUP=false
VPC_ID=""
SUBNET_ID=""
IGW_ID=""
SG_GATEKEEPER=""
SG_PROXY=""
SG_MYSQL=""
MANAGER_INSTANCE=""
WORKER1_INSTANCE=""
WORKER2_INSTANCE=""
PROXY_INSTANCE=""
GATEKEEPER_INSTANCE=""

# Fonctions utilitaires
print_header() {
    echo -e "\n${BLUE}========================================${NC}"
    echo -e "${BLUE}$1${NC}"
    echo -e "${BLUE}========================================${NC}\n"
}

print_success() {
    echo -e "${GREEN}✓ $1${NC}"
}

print_error() {
    echo -e "${RED}✗ $1${NC}"
}

print_info() {
    echo -e "${YELLOW}ℹ $1${NC}"
}

# Gestion des erreurs
cleanup_on_error() {
    print_error "Erreur detectee! Nettoyage des ressources..."
    cleanup_resources
    exit 1
}

trap cleanup_on_error ERR

# Fonction de cleanup
cleanup_resources() {
    print_header "NETTOYAGE DES RESSOURCES"

    # Terminer les instances
    if [ -n "$MANAGER_INSTANCE" ] || [ -n "$WORKER1_INSTANCE" ] || [ -n "$WORKER2_INSTANCE" ] || [ -n "$PROXY_INSTANCE" ] || [ -n "$GATEKEEPER_INSTANCE" ]; then
        print_info "Termination des instances EC2..."
        INSTANCES="$MANAGER_INSTANCE $WORKER1_INSTANCE $WORKER2_INSTANCE $PROXY_INSTANCE $GATEKEEPER_INSTANCE"
        INSTANCES=$(echo $INSTANCES | tr ' ' '\n' | grep -v '^$' | tr '\n' ' ')

        if [ -n "$INSTANCES" ]; then
            aws ec2 terminate-instances --instance-ids $INSTANCES --region $REGION > /dev/null 2>&1 || true
            print_info "Attente de la termination des instances..."
            aws ec2 wait instance-terminated --instance-ids $INSTANCES --region $REGION || true
            print_success "Instances terminees"
        fi
    fi

    sleep 10

    # Supprimer les security groups
    if [ -n "$SG_MYSQL" ]; then
        print_info "Suppression du security group MySQL..."
        aws ec2 delete-security-group --group-id $SG_MYSQL --region $REGION > /dev/null 2>&1 || true
    fi
    if [ -n "$SG_PROXY" ]; then
        print_info "Suppression du security group Proxy..."
        aws ec2 delete-security-group --group-id $SG_PROXY --region $REGION > /dev/null 2>&1 || true
    fi
    if [ -n "$SG_GATEKEEPER" ]; then
        print_info "Suppression du security group Gatekeeper..."
        aws ec2 delete-security-group --group-id $SG_GATEKEEPER --region $REGION > /dev/null 2>&1 || true
    fi

    sleep 5

    # Supprimer le subnet
    if [ -n "$SUBNET_ID" ]; then
        print_info "Suppression du subnet..."
        aws ec2 delete-subnet --subnet-id $SUBNET_ID --region $REGION > /dev/null 2>&1 || true
    fi

    # Detacher et supprimer l'Internet Gateway
    if [ -n "$IGW_ID" ] && [ -n "$VPC_ID" ]; then
        print_info "Detachement de l'Internet Gateway..."
        aws ec2 detach-internet-gateway --internet-gateway-id $IGW_ID --vpc-id $VPC_ID --region $REGION > /dev/null 2>&1 || true
        print_info "Suppression de l'Internet Gateway..."
        aws ec2 delete-internet-gateway --internet-gateway-id $IGW_ID --region $REGION > /dev/null 2>&1 || true
    fi

    # Supprimer le VPC
    if [ -n "$VPC_ID" ]; then
        print_info "Suppression du VPC..."
        aws ec2 delete-vpc --vpc-id $VPC_ID --region $REGION > /dev/null 2>&1 || true
        print_success "VPC supprime"
    fi

    # Supprimer la paire de cles
    print_info "Suppression de la paire de cles..."
    aws ec2 delete-key-pair --key-name $KEY_NAME --region $REGION > /dev/null 2>&1 || true
    rm -f $KEY_FILE
    print_success "Paire de cles supprimee"

    print_success "Nettoyage termine"
}

# Etape 1: Creer la paire de cles SSH
create_key_pair() {
    print_header "ETAPE 1/6: CREATION DE LA PAIRE DE CLES SSH"

    # Supprimer l'ancienne cle si elle existe
    aws ec2 delete-key-pair --key-name $KEY_NAME --region $REGION > /dev/null 2>&1 || true
    rm -f $KEY_FILE

    # Creer la nouvelle cle
    aws ec2 create-key-pair \
        --key-name $KEY_NAME \
        --region $REGION \
        --tag-specifications "ResourceType=key-pair,Tags=[{Key=Project,Value=$PROJECT_TAG}]" \
        --query 'KeyMaterial' \
        --output text > $KEY_FILE

    chmod 400 $KEY_FILE
    print_success "Paire de cles creee: $KEY_FILE"
}

# Etape 2: Creer l'infrastructure
create_infrastructure() {
    print_header "ETAPE 2/6: CREATION DE L'INFRASTRUCTURE AWS"

    # Creer le VPC
    print_info "Creation du VPC..."
    VPC_ID=$(aws ec2 create-vpc \
        --cidr-block 10.0.0.0/16 \
        --region $REGION \
        --tag-specifications "ResourceType=vpc,Tags=[{Key=Name,Value=$PROJECT_TAG-vpc}]" \
        --query 'Vpc.VpcId' \
        --output text)
    print_success "VPC cree: $VPC_ID"

    # Activer DNS
    aws ec2 modify-vpc-attribute --vpc-id $VPC_ID --enable-dns-hostnames --region $REGION
    aws ec2 modify-vpc-attribute --vpc-id $VPC_ID --enable-dns-support --region $REGION

    # Creer le subnet
    print_info "Creation du subnet..."
    SUBNET_ID=$(aws ec2 create-subnet \
        --vpc-id $VPC_ID \
        --cidr-block 10.0.1.0/24 \
        --availability-zone ${REGION}a \
        --region $REGION \
        --tag-specifications "ResourceType=subnet,Tags=[{Key=Name,Value=$PROJECT_TAG-subnet}]" \
        --query 'Subnet.SubnetId' \
        --output text)
    print_success "Subnet cree: $SUBNET_ID"

    # Activer l'IP publique automatique
    aws ec2 modify-subnet-attribute \
        --subnet-id $SUBNET_ID \
        --map-public-ip-on-launch \
        --region $REGION

    # Creer Internet Gateway
    print_info "Creation de l'Internet Gateway..."
    IGW_ID=$(aws ec2 create-internet-gateway \
        --region $REGION \
        --tag-specifications "ResourceType=internet-gateway,Tags=[{Key=Name,Value=$PROJECT_TAG-igw}]" \
        --query 'InternetGateway.InternetGatewayId' \
        --output text)

    aws ec2 attach-internet-gateway \
        --internet-gateway-id $IGW_ID \
        --vpc-id $VPC_ID \
        --region $REGION
    print_success "Internet Gateway cree: $IGW_ID"

    # Configurer la route
    ROUTE_TABLE_ID=$(aws ec2 describe-route-tables \
        --filters "Name=vpc-id,Values=$VPC_ID" \
        --region $REGION \
        --query 'RouteTables[0].RouteTableId' \
        --output text)

    aws ec2 create-route \
        --route-table-id $ROUTE_TABLE_ID \
        --destination-cidr-block 0.0.0.0/0 \
        --gateway-id $IGW_ID \
        --region $REGION > /dev/null

    # Creer les Security Groups
    print_info "Creation des Security Groups..."

    # SG Gatekeeper
    SG_GATEKEEPER=$(aws ec2 create-security-group \
        --group-name "$PROJECT_TAG-gatekeeper-sg" \
        --description "Security group pour le Gatekeeper" \
        --vpc-id $VPC_ID \
        --region $REGION \
        --tag-specifications "ResourceType=security-group,Tags=[{Key=Name,Value=$PROJECT_TAG-gatekeeper-sg}]" \
        --query 'GroupId' \
        --output text)

    aws ec2 authorize-security-group-ingress \
        --group-id $SG_GATEKEEPER \
        --ip-permissions \
            IpProtocol=tcp,FromPort=22,ToPort=22,IpRanges='[{CidrIp=0.0.0.0/0,Description="SSH"}]' \
            IpProtocol=tcp,FromPort=8080,ToPort=8080,IpRanges='[{CidrIp=0.0.0.0/0,Description="HTTP"}]' \
        --region $REGION

    # SG Proxy
    SG_PROXY=$(aws ec2 create-security-group \
        --group-name "$PROJECT_TAG-proxy-sg" \
        --description "Security group pour le Proxy" \
        --vpc-id $VPC_ID \
        --region $REGION \
        --tag-specifications "ResourceType=security-group,Tags=[{Key=Name,Value=$PROJECT_TAG-proxy-sg}]" \
        --query 'GroupId' \
        --output text)

    aws ec2 authorize-security-group-ingress \
        --group-id $SG_PROXY \
        --ip-permissions \
            IpProtocol=tcp,FromPort=22,ToPort=22,IpRanges='[{CidrIp=0.0.0.0/0,Description="SSH"}]' \
            IpProtocol=tcp,FromPort=5000,ToPort=5000,UserIdGroupPairs="[{GroupId=$SG_GATEKEEPER}]" \
        --region $REGION

    # SG MySQL
    SG_MYSQL=$(aws ec2 create-security-group \
        --group-name "$PROJECT_TAG-mysql-sg" \
        --description "Security group pour MySQL" \
        --vpc-id $VPC_ID \
        --region $REGION \
        --tag-specifications "ResourceType=security-group,Tags=[{Key=Name,Value=$PROJECT_TAG-mysql-sg}]" \
        --query 'GroupId' \
        --output text)

    aws ec2 authorize-security-group-ingress \
        --group-id $SG_MYSQL \
        --ip-permissions \
            IpProtocol=tcp,FromPort=22,ToPort=22,IpRanges='[{CidrIp=0.0.0.0/0,Description="SSH"}]' \
            IpProtocol=tcp,FromPort=3306,ToPort=3306,UserIdGroupPairs="[{GroupId=$SG_PROXY},{GroupId=$SG_MYSQL}]" \
        --region $REGION

    print_success "Security Groups crees"

    # Creer les instances
    print_info "Creation des instances EC2..."

    # MySQL Manager
    MANAGER_INSTANCE=$(aws ec2 run-instances \
        --image-id $UBUNTU_AMI \
        --instance-type $MYSQL_INSTANCE_TYPE \
        --key-name $KEY_NAME \
        --subnet-id $SUBNET_ID \
        --security-group-ids $SG_MYSQL \
        --region $REGION \
        --tag-specifications "ResourceType=instance,Tags=[{Key=Name,Value=$PROJECT_TAG-mysql-manager},{Key=Project,Value=$PROJECT_TAG}]" \
        --query 'Instances[0].InstanceId' \
        --output text)
    print_success "MySQL Manager cree: $MANAGER_INSTANCE"

    # MySQL Worker 1
    WORKER1_INSTANCE=$(aws ec2 run-instances \
        --image-id $UBUNTU_AMI \
        --instance-type $MYSQL_INSTANCE_TYPE \
        --key-name $KEY_NAME \
        --subnet-id $SUBNET_ID \
        --security-group-ids $SG_MYSQL \
        --region $REGION \
        --tag-specifications "ResourceType=instance,Tags=[{Key=Name,Value=$PROJECT_TAG-mysql-worker-1},{Key=Project,Value=$PROJECT_TAG}]" \
        --query 'Instances[0].InstanceId' \
        --output text)
    print_success "MySQL Worker 1 cree: $WORKER1_INSTANCE"

    # MySQL Worker 2
    WORKER2_INSTANCE=$(aws ec2 run-instances \
        --image-id $UBUNTU_AMI \
        --instance-type $MYSQL_INSTANCE_TYPE \
        --key-name $KEY_NAME \
        --subnet-id $SUBNET_ID \
        --security-group-ids $SG_MYSQL \
        --region $REGION \
        --tag-specifications "ResourceType=instance,Tags=[{Key=Name,Value=$PROJECT_TAG-mysql-worker-2},{Key=Project,Value=$PROJECT_TAG}]" \
        --query 'Instances[0].InstanceId' \
        --output text)
    print_success "MySQL Worker 2 cree: $WORKER2_INSTANCE"

    # Proxy
    PROXY_INSTANCE=$(aws ec2 run-instances \
        --image-id $UBUNTU_AMI \
        --instance-type $PROXY_INSTANCE_TYPE \
        --key-name $KEY_NAME \
        --subnet-id $SUBNET_ID \
        --security-group-ids $SG_PROXY \
        --region $REGION \
        --tag-specifications "ResourceType=instance,Tags=[{Key=Name,Value=$PROJECT_TAG-proxy},{Key=Project,Value=$PROJECT_TAG}]" \
        --query 'Instances[0].InstanceId' \
        --output text)
    print_success "Proxy cree: $PROXY_INSTANCE"

    # Gatekeeper
    GATEKEEPER_INSTANCE=$(aws ec2 run-instances \
        --image-id $UBUNTU_AMI \
        --instance-type $GATEKEEPER_INSTANCE_TYPE \
        --key-name $KEY_NAME \
        --subnet-id $SUBNET_ID \
        --security-group-ids $SG_GATEKEEPER \
        --region $REGION \
        --tag-specifications "ResourceType=instance,Tags=[{Key=Name,Value=$PROJECT_TAG-gatekeeper},{Key=Project,Value=$PROJECT_TAG}]" \
        --query 'Instances[0].InstanceId' \
        --output text)
    print_success "Gatekeeper cree: $GATEKEEPER_INSTANCE"

    # Attendre que les instances soient running
    print_info "Attente du demarrage des instances..."
    aws ec2 wait instance-running \
        --instance-ids $MANAGER_INSTANCE $WORKER1_INSTANCE $WORKER2_INSTANCE $PROXY_INSTANCE $GATEKEEPER_INSTANCE \
        --region $REGION

    print_info "Attente de la disponibilite SSH (90 secondes)..."
    sleep 90

    print_success "Infrastructure creee avec succes!"
}

# Etape 3: Recuperer les IPs
get_instance_ips() {
    print_header "ETAPE 3/6: RECUPERATION DES ADRESSES IP"

    MANAGER_PUBLIC_IP=$(aws ec2 describe-instances \
        --instance-ids $MANAGER_INSTANCE \
        --region $REGION \
        --query 'Reservations[0].Instances[0].PublicIpAddress' \
        --output text)
    MANAGER_PRIVATE_IP=$(aws ec2 describe-instances \
        --instance-ids $MANAGER_INSTANCE \
        --region $REGION \
        --query 'Reservations[0].Instances[0].PrivateIpAddress' \
        --output text)

    WORKER1_PUBLIC_IP=$(aws ec2 describe-instances \
        --instance-ids $WORKER1_INSTANCE \
        --region $REGION \
        --query 'Reservations[0].Instances[0].PublicIpAddress' \
        --output text)
    WORKER1_PRIVATE_IP=$(aws ec2 describe-instances \
        --instance-ids $WORKER1_INSTANCE \
        --region $REGION \
        --query 'Reservations[0].Instances[0].PrivateIpAddress' \
        --output text)

    WORKER2_PUBLIC_IP=$(aws ec2 describe-instances \
        --instance-ids $WORKER2_INSTANCE \
        --region $REGION \
        --query 'Reservations[0].Instances[0].PublicIpAddress' \
        --output text)
    WORKER2_PRIVATE_IP=$(aws ec2 describe-instances \
        --instance-ids $WORKER2_INSTANCE \
        --region $REGION \
        --query 'Reservations[0].Instances[0].PrivateIpAddress' \
        --output text)

    PROXY_PUBLIC_IP=$(aws ec2 describe-instances \
        --instance-ids $PROXY_INSTANCE \
        --region $REGION \
        --query 'Reservations[0].Instances[0].PublicIpAddress' \
        --output text)
    PROXY_PRIVATE_IP=$(aws ec2 describe-instances \
        --instance-ids $PROXY_INSTANCE \
        --region $REGION \
        --query 'Reservations[0].Instances[0].PrivateIpAddress' \
        --output text)

    GATEKEEPER_PUBLIC_IP=$(aws ec2 describe-instances \
        --instance-ids $GATEKEEPER_INSTANCE \
        --region $REGION \
        --query 'Reservations[0].Instances[0].PublicIpAddress' \
        --output text)
    GATEKEEPER_PRIVATE_IP=$(aws ec2 describe-instances \
        --instance-ids $GATEKEEPER_INSTANCE \
        --region $REGION \
        --query 'Reservations[0].Instances[0].PrivateIpAddress' \
        --output text)

    echo ""
    print_info "MySQL Manager: $MANAGER_PUBLIC_IP (private: $MANAGER_PRIVATE_IP)"
    print_info "MySQL Worker 1: $WORKER1_PUBLIC_IP (private: $WORKER1_PRIVATE_IP)"
    print_info "MySQL Worker 2: $WORKER2_PUBLIC_IP (private: $WORKER2_PRIVATE_IP)"
    print_info "Proxy: $PROXY_PUBLIC_IP (private: $PROXY_PRIVATE_IP)"
    print_info "Gatekeeper: $GATEKEEPER_PUBLIC_IP (private: $GATEKEEPER_PRIVATE_IP)"
    echo ""
}

# Etape 4: Installer MySQL via Python
install_mysql() {
    print_header "ETAPE 4/6: INSTALLATION DE MySQL ET REPLICATION"

    # Creer un fichier temporaire avec les infos d'infrastructure
    cat > /tmp/infra_temp.json <<EOF
{
  "mysql": {
    "manager_ip": "$MANAGER_PRIVATE_IP",
    "manager_public_ip": "$MANAGER_PUBLIC_IP",
    "worker_ips": ["$WORKER1_PRIVATE_IP", "$WORKER2_PRIVATE_IP"],
    "worker_public_ips": ["$WORKER1_PUBLIC_IP", "$WORKER2_PUBLIC_IP"]
  }
}
EOF

    # Utiliser le script Python pour deployer MySQL
    python3 -c "
import json
import sys
sys.path.insert(0, '.')
from deploy_mysql import deploy_mysql_cluster

with open('/tmp/infra_temp.json', 'r') as f:
    infra = json.load(f)

deploy_mysql_cluster(infra, '$KEY_FILE')
"

    print_success "MySQL installe et configure!"
}

# Etape 5: Deployer les applications via Python
deploy_applications() {
    print_header "ETAPE 5/6: DEPLOIEMENT DU PROXY ET GATEKEEPER"

    python3 -c "
import json
import sys
sys.path.insert(0, '.')
from deploy_apps import deploy_proxy, deploy_gatekeeper

infra = {
    'mysql': {
        'manager_ip': '$MANAGER_PRIVATE_IP',
        'worker_ips': ['$WORKER1_PRIVATE_IP', '$WORKER2_PRIVATE_IP']
    },
    'proxy': {
        'public_ip': '$PROXY_PUBLIC_IP',
        'private_ip': '$PROXY_PRIVATE_IP'
    },
    'gatekeeper': {
        'public_ip': '$GATEKEEPER_PUBLIC_IP',
        'private_ip': '$GATEKEEPER_PRIVATE_IP'
    }
}

deploy_proxy('$PROXY_PUBLIC_IP', '$KEY_FILE', '$MANAGER_PRIVATE_IP', ['$WORKER1_PRIVATE_IP', '$WORKER2_PRIVATE_IP'])
deploy_gatekeeper('$GATEKEEPER_PUBLIC_IP', '$KEY_FILE', '$PROXY_PRIVATE_IP')
"

    print_info "Attente du demarrage des services (30 secondes)..."
    sleep 30

    print_success "Applications deployees!"
}

# Etape 6: Executer les benchmarks
run_benchmarks() {
    print_header "ETAPE 6/6: EXECUTION DES BENCHMARKS"

    python3 benchmark.py $GATEKEEPER_PUBLIC_IP

    print_success "Benchmarks termines!"
}

# Afficher le resume
print_summary() {
    print_header "RESUME DU DEPLOIEMENT"

    echo -e "${GREEN}Infrastructure deployee avec succes!${NC}\n"
    echo "Gatekeeper (point d'entree public):"
    echo "  URL: http://$GATEKEEPER_PUBLIC_IP/query"
    echo "  API Key: secret_api_key_123"
    echo ""
    echo "Proxy (Trusted Host):"
    echo "  IP: $PROXY_PUBLIC_IP"
    echo ""
    echo "MySQL Cluster:"
    echo "  Manager: $MANAGER_PUBLIC_IP"
    echo "  Worker 1: $WORKER1_PUBLIC_IP"
    echo "  Worker 2: $WORKER2_PUBLIC_IP"
    echo ""
}

# Programme principal
main() {
    # Parser les arguments
    for arg in "$@"; do
        case $arg in
            --skip-cleanup)
                SKIP_CLEANUP=true
                shift
                ;;
        esac
    done

    echo -e "${BLUE}"
    echo "=========================================="
    echo "  DEPLOIEMENT AUTOMATISE COMPLET"
    echo "  MySQL Cluster avec Proxy et Gatekeeper"
    echo "  LOG8415E - Advanced Cloud Computing"
    echo "=========================================="
    echo -e "${NC}"

    START_TIME=$(date +%s)

    create_key_pair
    create_infrastructure
    get_instance_ips
    install_mysql
    deploy_applications
    run_benchmarks

    print_summary

    END_TIME=$(date +%s)
    DURATION=$((END_TIME - START_TIME))
    print_success "Temps total: $((DURATION / 60)) minutes $((DURATION % 60)) secondes"

    if [ "$SKIP_CLEANUP" = false ]; then
        echo ""
        print_info "Attente de 10 secondes avant le cleanup..."
        print_info "(Ctrl+C pour annuler)"
        sleep 10
        cleanup_resources
    else
        echo ""
        print_info "Cleanup saute (--skip-cleanup)"
        print_info "Pour nettoyer manuellement: ./cleanup.sh"
    fi

    print_header "DEPLOIEMENT TERMINE AVEC SUCCES!"
}

# Executer le script principal
main "$@"
