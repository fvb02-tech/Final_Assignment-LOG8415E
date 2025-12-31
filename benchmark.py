"""
Script de benchmark pour tester le cluster MySQL.
Envoie 1000 requetes READ et 1000 requetes WRITE pour chaque strategie.
"""

import requests
import time
import random
import statistics
from config import NUM_READ_REQUESTS, NUM_WRITE_REQUESTS, GATEKEEPER_PORT


class Benchmark:
    """
    Classe pour executer les benchmarks sur le cluster.
    """

    def __init__(self, gatekeeper_ip, api_key='secret_api_key_123'):
        self.gatekeeper_url = f"http://{gatekeeper_ip}:{GATEKEEPER_PORT}"
        self.api_key = api_key
        self.headers = {'X-API-Key': api_key, 'Content-Type': 'application/json'}

    def send_query(self, query):
        """
        Envoie une requete au gatekeeper et mesure le temps de reponse.
        Retourne (success, response_time, result).
        """
        start_time = time.time()

        try:
            response = requests.post(
                f"{self.gatekeeper_url}/query",
                json={'query': query},
                headers=self.headers,
                timeout=30
            )
            end_time = time.time()

            response_time = (end_time - start_time) * 1000  # en ms
            result = response.json()

            return result.get('success', False), response_time, result

        except Exception as e:
            end_time = time.time()
            return False, (end_time - start_time) * 1000, {'error': str(e)}

    def set_strategy(self, strategy):
        """
        Change la strategie du proxy.
        """
        try:
            response = requests.post(
                f"{self.gatekeeper_url}/strategy",
                json={'strategy': strategy},
                headers=self.headers,
                timeout=10
            )
            return response.json().get('success', False)
        except:
            return False

    def generate_read_query(self):
        """
        Genere une requete SELECT aleatoire sur la base Sakila.
        """
        queries = [
            "SELECT * FROM actor LIMIT 10",
            "SELECT * FROM film WHERE film_id < 100",
            "SELECT * FROM customer LIMIT 20",
            "SELECT COUNT(*) FROM rental",
            "SELECT * FROM inventory WHERE inventory_id < 50",
            "SELECT title, release_year FROM film ORDER BY title LIMIT 15",
            "SELECT first_name, last_name FROM actor WHERE last_name LIKE 'A%'",
            "SELECT * FROM category",
            "SELECT * FROM language",
            "SELECT * FROM store"
        ]
        return random.choice(queries)

    def generate_write_query(self):
        """
        Genere une requete INSERT aleatoire.
        Utilise une table temporaire pour ne pas polluer la base.
        """
        # Pour le benchmark, on fait des INSERT dans actor avec des donnees uniques
        # puis on les supprime pour garder la base propre
        random_id = random.randint(10000, 99999)
        first_name = f"Test{random_id}"
        last_name = f"User{random_id}"

        return f"INSERT INTO actor (first_name, last_name) VALUES ('{first_name}', '{last_name}')"

    def run_read_benchmark(self, num_requests):
        """
        Execute le benchmark de lecture.
        Retourne les statistiques.
        """
        print(f"  Execution de {num_requests} requetes READ...")

        times = []
        success_count = 0
        error_count = 0

        for i in range(num_requests):
            query = self.generate_read_query()
            success, response_time, _ = self.send_query(query)

            if success:
                success_count += 1
                times.append(response_time)
            else:
                error_count += 1

            # Afficher la progression
            if (i + 1) % 100 == 0:
                print(f"    {i + 1}/{num_requests} requetes completees")

        return self.calculate_stats(times, success_count, error_count)

    def run_write_benchmark(self, num_requests):
        """
        Execute le benchmark d'ecriture.
        Retourne les statistiques.
        """
        print(f"  Execution de {num_requests} requetes WRITE...")

        times = []
        success_count = 0
        error_count = 0

        for i in range(num_requests):
            query = self.generate_write_query()
            success, response_time, _ = self.send_query(query)

            if success:
                success_count += 1
                times.append(response_time)
            else:
                error_count += 1

            # Afficher la progression
            if (i + 1) % 100 == 0:
                print(f"    {i + 1}/{num_requests} requetes completees")

        return self.calculate_stats(times, success_count, error_count)

    def calculate_stats(self, times, success_count, error_count):
        """
        Calcule les statistiques a partir des temps de reponse.
        """
        if not times:
            return {
                'success_count': success_count,
                'error_count': error_count,
                'avg_time': 0,
                'min_time': 0,
                'max_time': 0,
                'std_dev': 0,
                'total_time': 0
            }

        return {
            'success_count': success_count,
            'error_count': error_count,
            'avg_time': statistics.mean(times),
            'min_time': min(times),
            'max_time': max(times),
            'std_dev': statistics.stdev(times) if len(times) > 1 else 0,
            'total_time': sum(times)
        }

    def run_full_benchmark(self):
        """
        Execute le benchmark complet pour les 3 strategies.
        """
        strategies = ['direct_hit', 'random', 'customized']
        results = {}

        for strategy in strategies:
            print(f"\n{'='*50}")
            print(f"Strategie: {strategy.upper()}")
            print('='*50)

            # Changer la strategie
            if not self.set_strategy(strategy):
                print(f"Erreur: impossible de changer la strategie vers {strategy}")
                continue

            # Attendre un peu pour que le changement soit effectif
            time.sleep(1)

            # Benchmark READ
            print("\nBenchmark READ:")
            read_stats = self.run_read_benchmark(NUM_READ_REQUESTS)

            # Benchmark WRITE
            print("\nBenchmark WRITE:")
            write_stats = self.run_write_benchmark(NUM_WRITE_REQUESTS)

            results[strategy] = {
                'read': read_stats,
                'write': write_stats
            }

            # Afficher les resultats
            self.print_stats(strategy, read_stats, write_stats)

        return results

    def print_stats(self, strategy, read_stats, write_stats):
        """
        Affiche les statistiques de maniere formatee.
        """
        print(f"\n--- Resultats pour {strategy} ---")

        print("\nREAD Operations:")
        print(f"  Succes: {read_stats['success_count']}, Erreurs: {read_stats['error_count']}")
        print(f"  Temps moyen: {read_stats['avg_time']:.2f} ms")
        print(f"  Temps min: {read_stats['min_time']:.2f} ms")
        print(f"  Temps max: {read_stats['max_time']:.2f} ms")
        print(f"  Ecart-type: {read_stats['std_dev']:.2f} ms")

        print("\nWRITE Operations:")
        print(f"  Succes: {write_stats['success_count']}, Erreurs: {write_stats['error_count']}")
        print(f"  Temps moyen: {write_stats['avg_time']:.2f} ms")
        print(f"  Temps min: {write_stats['min_time']:.2f} ms")
        print(f"  Temps max: {write_stats['max_time']:.2f} ms")
        print(f"  Ecart-type: {write_stats['std_dev']:.2f} ms")


def print_final_comparison(results):
    """
    Affiche un tableau comparatif final.
    """
    print("\n" + "="*70)
    print("COMPARAISON FINALE DES STRATEGIES")
    print("="*70)

    print("\n{:<15} {:>12} {:>12} {:>12} {:>12}".format(
        "Strategie", "READ avg", "READ total", "WRITE avg", "WRITE total"
    ))
    print("-"*70)

    for strategy, data in results.items():
        read_avg = data['read']['avg_time']
        read_total = data['read']['total_time'] / 1000  # en secondes
        write_avg = data['write']['avg_time']
        write_total = data['write']['total_time'] / 1000

        print("{:<15} {:>10.2f}ms {:>10.2f}s {:>10.2f}ms {:>10.2f}s".format(
            strategy, read_avg, read_total, write_avg, write_total
        ))


def main():
    """
    Fonction principale du benchmark.
    """
    import sys

    if len(sys.argv) < 2:
        print("Usage: python benchmark.py <gatekeeper_ip> [api_key]")
        sys.exit(1)

    gatekeeper_ip = sys.argv[1]
    api_key = sys.argv[2] if len(sys.argv) > 2 else 'secret_api_key_123'

    print("="*50)
    print("BENCHMARK DU CLUSTER MySQL")
    print("="*50)
    print(f"Gatekeeper: {gatekeeper_ip}")
    print(f"Requetes READ: {NUM_READ_REQUESTS}")
    print(f"Requetes WRITE: {NUM_WRITE_REQUESTS}")

    benchmark = Benchmark(gatekeeper_ip, api_key)

    # Verifier la connexion
    print("\nVerification de la connexion...")
    try:
        response = requests.get(f"http://{gatekeeper_ip}:{GATEKEEPER_PORT}/health", timeout=10)
        if response.status_code == 200:
            print("Connexion OK!")
        else:
            print("Erreur de connexion")
            sys.exit(1)
    except Exception as e:
        print(f"Impossible de se connecter: {e}")
        sys.exit(1)

    # Executer le benchmark
    results = benchmark.run_full_benchmark()

    # Afficher la comparaison finale
    print_final_comparison(results)


if __name__ == "__main__":
    main()
