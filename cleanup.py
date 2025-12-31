#!/usr/bin/env python3
"""
Script pour supprimer toutes les ressources AWS creees par le deploiement.
Utilise les informations sauvegardees dans infrastructure_info.json.
"""

import boto3
import json
import time
import os
from config import AWS_REGION, PROJECT_TAG


def get_ec2_client():
    return boto3.client('ec2', region_name=AWS_REGION)


def get_ec2_resource():
    return boto3.resource('ec2', region_name=AWS_REGION)


def load_infrastructure_info(filename='infrastructure_info.json'):
    """
    Charge les informations de l'infrastructure.
    """
    if not os.path.exists(filename):
        print(f"Fichier {filename} non trouve")
        return None

    with open(filename, 'r') as f:
        return json.load(f)


def terminate_instances(ec2_client, instance_ids):
    """
    Termine les instances EC2.
    """
    if not instance_ids:
        return

    print(f"Termination des instances: {instance_ids}")

    ec2_client.terminate_instances(InstanceIds=instance_ids)

    # Attendre que les instances soient terminees
    waiter = ec2_client.get_waiter('instance_terminated')
    print("Attente de la termination des instances...")
    waiter.wait(InstanceIds=instance_ids)

    print("Instances terminees.")


def delete_security_groups(ec2_client, security_group_ids):
    """
    Supprime les security groups avec plusieurs tentatives.
    """
    # Attendre que les ENI soient liberees
    time.sleep(15)

    for sg_id in security_group_ids:
        # Essayer plusieurs fois (les ENI peuvent prendre du temps a se liberer)
        for attempt in range(5):
            try:
                print(f"Suppression du security group: {sg_id} (tentative {attempt+1})")
                ec2_client.delete_security_group(GroupId=sg_id)
                print(f"  Supprime avec succes")
                break
            except Exception as e:
                if attempt < 4:
                    print(f"  Erreur (nouvelle tentative dans 10s): {e}")
                    time.sleep(10)
                else:
                    print(f"  Erreur finale: {e}")


def delete_vpc(ec2_client, vpc_id):
    """
    Supprime le VPC et toutes ses dependances.
    """
    print(f"Suppression du VPC: {vpc_id}")

    # Supprimer les Network Interfaces (ENI) en premier
    print("  Suppression des Network Interfaces...")
    enis = ec2_client.describe_network_interfaces(
        Filters=[{'Name': 'vpc-id', 'Values': [vpc_id]}]
    )
    for eni in enis['NetworkInterfaces']:
        eni_id = eni['NetworkInterfaceId']
        try:
            # Detacher si attache
            if 'Attachment' in eni:
                attachment_id = eni['Attachment']['AttachmentId']
                print(f"    Detachement de l'ENI: {eni_id}")
                ec2_client.detach_network_interface(AttachmentId=attachment_id, Force=True)
                time.sleep(5)

            print(f"    Suppression de l'ENI: {eni_id}")
            ec2_client.delete_network_interface(NetworkInterfaceId=eni_id)
        except Exception as e:
            print(f"      Erreur: {e}")

    time.sleep(10)

    # Supprimer les Internet Gateways
    igws = ec2_client.describe_internet_gateways(
        Filters=[{'Name': 'attachment.vpc-id', 'Values': [vpc_id]}]
    )
    for igw in igws['InternetGateways']:
        igw_id = igw['InternetGatewayId']
        print(f"  Detachement de l'Internet Gateway: {igw_id}")
        ec2_client.detach_internet_gateway(InternetGatewayId=igw_id, VpcId=vpc_id)
        print(f"  Suppression de l'Internet Gateway: {igw_id}")
        ec2_client.delete_internet_gateway(InternetGatewayId=igw_id)

    # Supprimer les subnets
    subnets = ec2_client.describe_subnets(
        Filters=[{'Name': 'vpc-id', 'Values': [vpc_id]}]
    )
    for subnet in subnets['Subnets']:
        subnet_id = subnet['SubnetId']
        print(f"  Suppression du subnet: {subnet_id}")
        try:
            ec2_client.delete_subnet(SubnetId=subnet_id)
        except Exception as e:
            print(f"    Erreur: {e}")

    time.sleep(5)

    # Supprimer les security groups (sauf default)
    print("  Suppression des security groups...")
    sgs = ec2_client.describe_security_groups(
        Filters=[{'Name': 'vpc-id', 'Values': [vpc_id]}]
    )
    sg_list = [sg for sg in sgs['SecurityGroups'] if sg['GroupName'] != 'default']

    # Etape 1: Supprimer toutes les regles ingress/egress qui referencent d'autres SGs
    print("    Suppression des regles de security groups...")
    for sg in sg_list:
        sg_id = sg['GroupId']
        try:
            # Supprimer les regles ingress
            if sg.get('IpPermissions'):
                ec2_client.revoke_security_group_ingress(
                    GroupId=sg_id,
                    IpPermissions=sg['IpPermissions']
                )
            # Supprimer les regles egress (sauf la regle par defaut)
            if sg.get('IpPermissionsEgress'):
                ec2_client.revoke_security_group_egress(
                    GroupId=sg_id,
                    IpPermissions=sg['IpPermissionsEgress']
                )
        except Exception as e:
            print(f"      Erreur revoke {sg_id}: {e}")

    time.sleep(5)

    # Etape 2: Supprimer les security groups avec plusieurs tentatives
    sg_ids = [sg['GroupId'] for sg in sg_list]

    for attempt in range(3):
        remaining_sgs = []
        for sg_id in sg_ids:
            try:
                print(f"  Suppression du security group: {sg_id}")
                ec2_client.delete_security_group(GroupId=sg_id)
            except Exception as e:
                print(f"    Erreur: {e}")
                remaining_sgs.append(sg_id)

        sg_ids = remaining_sgs
        if not sg_ids:
            break

        if attempt < 2:
            print(f"  Nouvelle tentative dans 10 secondes...")
            time.sleep(10)

    # Supprimer le VPC
    for attempt in range(3):
        try:
            print(f"  Suppression du VPC (tentative {attempt+1})...")
            ec2_client.delete_vpc(VpcId=vpc_id)
            print("VPC supprime.")
            return
        except Exception as e:
            if attempt < 2:
                print(f"    Erreur (nouvelle tentative dans 10s): {e}")
                time.sleep(10)
            else:
                print(f"    Erreur finale: {e}")
                raise


def cleanup_by_tag():
    """
    Methode alternative: nettoie toutes les ressources avec le tag du projet.
    Utile si infrastructure_info.json est perdu.
    """
    ec2_client = get_ec2_client()

    print(f"Recherche des ressources avec le tag Project={PROJECT_TAG}...")

    # Trouver les instances
    instances = ec2_client.describe_instances(
        Filters=[
            {'Name': 'tag:Project', 'Values': [PROJECT_TAG]},
            {'Name': 'instance-state-name', 'Values': ['running', 'stopped', 'pending']}
        ]
    )

    instance_ids = []
    for reservation in instances['Reservations']:
        for instance in reservation['Instances']:
            instance_ids.append(instance['InstanceId'])

    if instance_ids:
        terminate_instances(ec2_client, instance_ids)

    # Trouver les VPCs
    vpcs = ec2_client.describe_vpcs(
        Filters=[{'Name': 'tag:Name', 'Values': [f'{PROJECT_TAG}-vpc']}]
    )

    for vpc in vpcs['Vpcs']:
        delete_vpc(ec2_client, vpc['VpcId'])


def cleanup():
    """
    Fonction principale de nettoyage.
    """
    print("="*50)
    print("NETTOYAGE DES RESSOURCES AWS")
    print("="*50)

    # Essayer de charger les infos sauvegardees
    info = load_infrastructure_info()

    ec2_client = get_ec2_client()

    if info:
        # Collecter tous les IDs d'instances
        instance_ids = []
        instance_ids.extend(info['mysql']['instance_ids'])
        instance_ids.append(info['proxy']['instance_id'])
        instance_ids.append(info['gatekeeper']['instance_id'])

        # Terminer les instances
        terminate_instances(ec2_client, instance_ids)

        # Supprimer le VPC (et ses dependances)
        time.sleep(10)  # Attendre que les ENIs soient liberees
        delete_vpc(ec2_client, info['vpc_id'])

        # Supprimer le fichier d'info
        os.remove('infrastructure_info.json')
        print("Fichier infrastructure_info.json supprime.")

    else:
        print("Tentative de nettoyage par tag...")
        cleanup_by_tag()

    print("\n" + "="*50)
    print("NETTOYAGE TERMINE")
    print("="*50)


def main():
    import sys

    print("ATTENTION: Ce script va supprimer TOUTES les ressources AWS du projet!")
    print("Tapez 'oui' pour confirmer: ", end='')

    confirmation = input()
    if confirmation.lower() != 'oui':
        print("Annule.")
        sys.exit(0)

    cleanup()


if __name__ == "__main__":
    main()
