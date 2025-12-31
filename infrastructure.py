"""
Module pour creer l'infrastructure AWS: VPC, Security Groups, et instances EC2.
"""

import boto3
import time
from config import (
    AWS_REGION, MYSQL_INSTANCE_TYPE, PROXY_INSTANCE_TYPE,
    GATEKEEPER_INSTANCE_TYPE, UBUNTU_AMI, KEY_NAME,
    MYSQL_PORT, PROXY_PORT, GATEKEEPER_PORT, NUM_WORKERS, PROJECT_TAG
)


def get_ec2_client():
    """Retourne un client EC2 pour la region configuree."""
    return boto3.client('ec2', region_name=AWS_REGION)


def get_ec2_resource():
    """Retourne une ressource EC2 pour la region configuree."""
    return boto3.resource('ec2', region_name=AWS_REGION)


def create_vpc(ec2_client):
    """
    Cree un VPC avec un sous-reseau public.
    Retourne le VPC ID et le Subnet ID.
    """
    print("Creation du VPC...")

    # Creer le VPC
    vpc_response = ec2_client.create_vpc(
        CidrBlock='10.0.0.0/16',
        TagSpecifications=[{
            'ResourceType': 'vpc',
            'Tags': [{'Key': 'Name', 'Value': f'{PROJECT_TAG}-vpc'}]
        }]
    )
    vpc_id = vpc_response['Vpc']['VpcId']

    # Activer les DNS hostnames
    ec2_client.modify_vpc_attribute(VpcId=vpc_id, EnableDnsHostnames={'Value': True})
    ec2_client.modify_vpc_attribute(VpcId=vpc_id, EnableDnsSupport={'Value': True})

    # Creer un subnet public
    subnet_response = ec2_client.create_subnet(
        VpcId=vpc_id,
        CidrBlock='10.0.1.0/24',
        AvailabilityZone=f'{AWS_REGION}a',
        TagSpecifications=[{
            'ResourceType': 'subnet',
            'Tags': [{'Key': 'Name', 'Value': f'{PROJECT_TAG}-subnet'}]
        }]
    )
    subnet_id = subnet_response['Subnet']['SubnetId']

    # Activer l'attribution automatique d'IP publiques
    ec2_client.modify_subnet_attribute(
        SubnetId=subnet_id,
        MapPublicIpOnLaunch={'Value': True}
    )

    # Creer une Internet Gateway
    igw_response = ec2_client.create_internet_gateway(
        TagSpecifications=[{
            'ResourceType': 'internet-gateway',
            'Tags': [{'Key': 'Name', 'Value': f'{PROJECT_TAG}-igw'}]
        }]
    )
    igw_id = igw_response['InternetGateway']['InternetGatewayId']

    # Attacher l'Internet Gateway au VPC
    ec2_client.attach_internet_gateway(InternetGatewayId=igw_id, VpcId=vpc_id)

    # Configurer la table de routage
    route_tables = ec2_client.describe_route_tables(
        Filters=[{'Name': 'vpc-id', 'Values': [vpc_id]}]
    )
    route_table_id = route_tables['RouteTables'][0]['RouteTableId']

    ec2_client.create_route(
        RouteTableId=route_table_id,
        DestinationCidrBlock='0.0.0.0/0',
        GatewayId=igw_id
    )

    print(f"VPC cree: {vpc_id}")
    print(f"Subnet cree: {subnet_id}")

    return vpc_id, subnet_id


def create_security_groups(ec2_client, vpc_id):
    """
    Cree les security groups pour chaque composant.
    Retourne un dictionnaire avec les IDs des security groups.
    """
    print("Creation des Security Groups...")

    security_groups = {}

    # Security Group pour le Gatekeeper (expose a internet)
    gatekeeper_sg = ec2_client.create_security_group(
        GroupName=f'{PROJECT_TAG}-gatekeeper-sg',
        Description='Security group pour le Gatekeeper - acces public',
        VpcId=vpc_id,
        TagSpecifications=[{
            'ResourceType': 'security-group',
            'Tags': [{'Key': 'Name', 'Value': f'{PROJECT_TAG}-gatekeeper-sg'}]
        }]
    )
    security_groups['gatekeeper'] = gatekeeper_sg['GroupId']

    # Security Group pour le Proxy (Trusted Host) - acces interne seulement
    proxy_sg = ec2_client.create_security_group(
        GroupName=f'{PROJECT_TAG}-proxy-sg',
        Description='Security group pour le Proxy - acces interne',
        VpcId=vpc_id,
        TagSpecifications=[{
            'ResourceType': 'security-group',
            'Tags': [{'Key': 'Name', 'Value': f'{PROJECT_TAG}-proxy-sg'}]
        }]
    )
    security_groups['proxy'] = proxy_sg['GroupId']

    # Security Group pour MySQL (manager et workers)
    mysql_sg = ec2_client.create_security_group(
        GroupName=f'{PROJECT_TAG}-mysql-sg',
        Description='Security group pour MySQL cluster',
        VpcId=vpc_id,
        TagSpecifications=[{
            'ResourceType': 'security-group',
            'Tags': [{'Key': 'Name', 'Value': f'{PROJECT_TAG}-mysql-sg'}]
        }]
    )
    security_groups['mysql'] = mysql_sg['GroupId']

    # Regles pour le Gatekeeper
    # - SSH depuis partout (pour administration)
    # - HTTP depuis partout (pour les requetes)
    ec2_client.authorize_security_group_ingress(
        GroupId=security_groups['gatekeeper'],
        IpPermissions=[
            {
                'IpProtocol': 'tcp',
                'FromPort': 22,
                'ToPort': 22,
                'IpRanges': [{'CidrIp': '0.0.0.0/0', 'Description': 'SSH'}]
            },
            {
                'IpProtocol': 'tcp',
                'FromPort': GATEKEEPER_PORT,
                'ToPort': GATEKEEPER_PORT,
                'IpRanges': [{'CidrIp': '0.0.0.0/0', 'Description': 'HTTP API'}]
            }
        ]
    )

    # Regles pour le Proxy (Trusted Host)
    # - Acces SEULEMENT depuis le Gatekeeper
    # - SSH depuis partout (pour le deploiement initial)
    ec2_client.authorize_security_group_ingress(
        GroupId=security_groups['proxy'],
        IpPermissions=[
            {
                'IpProtocol': 'tcp',
                'FromPort': 22,
                'ToPort': 22,
                'IpRanges': [{'CidrIp': '0.0.0.0/0', 'Description': 'SSH'}]
            },
            {
                'IpProtocol': 'tcp',
                'FromPort': PROXY_PORT,
                'ToPort': PROXY_PORT,
                'UserIdGroupPairs': [{'GroupId': security_groups['gatekeeper']}]
            }
        ]
    )

    # Regles pour MySQL
    # - MySQL port depuis le Proxy seulement
    # - MySQL port entre les instances MySQL (pour replication)
    # - SSH depuis partout (pour le deploiement initial)
    ec2_client.authorize_security_group_ingress(
        GroupId=security_groups['mysql'],
        IpPermissions=[
            {
                'IpProtocol': 'tcp',
                'FromPort': 22,
                'ToPort': 22,
                'IpRanges': [{'CidrIp': '0.0.0.0/0', 'Description': 'SSH'}]
            },
            {
                'IpProtocol': 'tcp',
                'FromPort': MYSQL_PORT,
                'ToPort': MYSQL_PORT,
                'UserIdGroupPairs': [{'GroupId': security_groups['proxy']}]
            },
            {
                'IpProtocol': 'tcp',
                'FromPort': MYSQL_PORT,
                'ToPort': MYSQL_PORT,
                'UserIdGroupPairs': [{'GroupId': security_groups['mysql']}]
            }
        ]
    )

    print(f"Security Groups crees: {security_groups}")
    return security_groups


def create_instance(ec2_resource, instance_type, security_group_id, subnet_id,
                    name, user_data=""):
    """
    Cree une instance EC2.
    Retourne l'objet instance.
    """
    instances = ec2_resource.create_instances(
        ImageId=UBUNTU_AMI,
        InstanceType=instance_type,
        KeyName=KEY_NAME,
        MinCount=1,
        MaxCount=1,
        NetworkInterfaces=[{
            'SubnetId': subnet_id,
            'DeviceIndex': 0,
            'AssociatePublicIpAddress': True,
            'Groups': [security_group_id]
        }],
        UserData=user_data,
        TagSpecifications=[{
            'ResourceType': 'instance',
            'Tags': [
                {'Key': 'Name', 'Value': name},
                {'Key': 'Project', 'Value': PROJECT_TAG}
            ]
        }]
    )

    return instances[0]


def create_mysql_instances(ec2_resource, security_group_id, subnet_id):
    """
    Cree les instances MySQL (1 manager + workers).
    Retourne une liste avec le manager en premier, puis les workers.
    """
    print("Creation des instances MySQL...")

    instances = []

    # Creer le manager
    manager = create_instance(
        ec2_resource,
        MYSQL_INSTANCE_TYPE,
        security_group_id,
        subnet_id,
        f'{PROJECT_TAG}-mysql-manager'
    )
    instances.append(manager)
    print(f"Manager cree: {manager.id}")

    # Creer les workers
    for i in range(NUM_WORKERS):
        worker = create_instance(
            ec2_resource,
            MYSQL_INSTANCE_TYPE,
            security_group_id,
            subnet_id,
            f'{PROJECT_TAG}-mysql-worker-{i+1}'
        )
        instances.append(worker)
        print(f"Worker {i+1} cree: {worker.id}")

    return instances


def create_proxy_instance(ec2_resource, security_group_id, subnet_id):
    """Cree l'instance Proxy (Trusted Host)."""
    print("Creation de l'instance Proxy...")

    proxy = create_instance(
        ec2_resource,
        PROXY_INSTANCE_TYPE,
        security_group_id,
        subnet_id,
        f'{PROJECT_TAG}-proxy'
    )

    print(f"Proxy cree: {proxy.id}")
    return proxy


def create_gatekeeper_instance(ec2_resource, security_group_id, subnet_id):
    """Cree l'instance Gatekeeper."""
    print("Creation de l'instance Gatekeeper...")

    gatekeeper = create_instance(
        ec2_resource,
        GATEKEEPER_INSTANCE_TYPE,
        security_group_id,
        subnet_id,
        f'{PROJECT_TAG}-gatekeeper'
    )

    print(f"Gatekeeper cree: {gatekeeper.id}")
    return gatekeeper


def wait_for_instances(instances):
    """Attend que toutes les instances soient en etat 'running'."""
    print("Attente du demarrage des instances...")

    for instance in instances:
        instance.wait_until_running()
        instance.reload()
        print(f"Instance {instance.id} est running - IP: {instance.public_ip_address}")

    # Attendre un peu plus pour que SSH soit disponible
    print("Attente de la disponibilite SSH (90 secondes)...")
    time.sleep(90)


def get_instance_ips(instances):
    """
    Retourne les IPs publiques et privees des instances.
    Format: {'public': [...], 'private': [...]}
    """
    public_ips = []
    private_ips = []

    for instance in instances:
        instance.reload()
        public_ips.append(instance.public_ip_address)
        private_ips.append(instance.private_ip_address)

    return {'public': public_ips, 'private': private_ips}


def create_infrastructure():
    """
    Fonction principale pour creer toute l'infrastructure.
    Retourne un dictionnaire avec toutes les informations necessaires.
    """
    ec2_client = get_ec2_client()
    ec2_resource = get_ec2_resource()

    # Creer le VPC et le subnet
    vpc_id, subnet_id = create_vpc(ec2_client)

    # Creer les security groups
    security_groups = create_security_groups(ec2_client, vpc_id)

    # Creer les instances
    mysql_instances = create_mysql_instances(
        ec2_resource, security_groups['mysql'], subnet_id
    )
    proxy_instance = create_proxy_instance(
        ec2_resource, security_groups['proxy'], subnet_id
    )
    gatekeeper_instance = create_gatekeeper_instance(
        ec2_resource, security_groups['gatekeeper'], subnet_id
    )

    # Attendre que tout soit pret
    all_instances = mysql_instances + [proxy_instance, gatekeeper_instance]
    wait_for_instances(all_instances)

    # Recuperer les IPs
    mysql_ips = get_instance_ips(mysql_instances)
    proxy_ips = get_instance_ips([proxy_instance])
    gatekeeper_ips = get_instance_ips([gatekeeper_instance])

    infrastructure = {
        'vpc_id': vpc_id,
        'subnet_id': subnet_id,
        'security_groups': security_groups,
        'mysql': {
            'instances': mysql_instances,
            'manager_ip': mysql_ips['private'][0],
            'manager_public_ip': mysql_ips['public'][0],
            'worker_ips': mysql_ips['private'][1:],
            'worker_public_ips': mysql_ips['public'][1:]
        },
        'proxy': {
            'instance': proxy_instance,
            'private_ip': proxy_ips['private'][0],
            'public_ip': proxy_ips['public'][0]
        },
        'gatekeeper': {
            'instance': gatekeeper_instance,
            'private_ip': gatekeeper_ips['private'][0],
            'public_ip': gatekeeper_ips['public'][0]
        }
    }

    return infrastructure


if __name__ == "__main__":
    # Test de la creation d'infrastructure
    infra = create_infrastructure()
    print("\n=== Infrastructure creee ===")
    print(f"MySQL Manager: {infra['mysql']['manager_public_ip']}")
    print(f"MySQL Workers: {infra['mysql']['worker_public_ips']}")
    print(f"Proxy: {infra['proxy']['public_ip']}")
    print(f"Gatekeeper: {infra['gatekeeper']['public_ip']}")
