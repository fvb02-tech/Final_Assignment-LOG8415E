# LOG8415E Final Project - MySQL Cluster with Proxy and Gatekeeper Patterns

A fully automated deployment of a MySQL cluster on AWS implementing the Proxy Pattern (Trusted Host) and Gatekeeper Pattern for security. Includes master-slave replication, sysbench validation, and comprehensive performance benchmarking.

## Quick Start

### Prerequisites
- AWS CLI configured with appropriate credentials
- Python 3.8+
- Linux/macOS environment

### Installation
```bash
pip install -r requirements.txt
```

### Deploy Everything
```bash
./deploy_all.sh
```

This single command will:
1. Create AWS infrastructure (VPC, Security Groups, 5 EC2 instances)
2. Install and configure MySQL cluster with replication
3. Deploy Proxy and Gatekeeper as systemd services
4. Run sysbench validation on all MySQL nodes
5. Execute 6000 benchmark requests (1000 READ + 1000 WRITE per strategy)
6. Optionally cleanup all resources

**Duration**: ~107 minutes

**To keep infrastructure up for inspection**: `./deploy_all.sh --skip-cleanup`

## Architecture

```
Internet → Gatekeeper (t2.large, port 8080)
              ↓
           Proxy (t2.large, port 5000)
              ↓
        MySQL Cluster (3× t2.micro, port 3306)
          ├─ Manager (source)
          ├─ Worker 1 (replica)
          └─ Worker 2 (replica)
```

**Security Layers**:
- Gatekeeper: Public-facing, SQL injection prevention, API key validation
- Proxy: Internal only, intelligent query routing
- MySQL: Accessible only from Proxy

## Proxy Routing Strategies

The Proxy implements three routing strategies:

1. **direct_hit**: All queries → Manager
2. **random**: WRITE → Manager, READ → Random worker
3. **customized**: WRITE → Manager, READ → Worker with lowest ping latency

## Results

All results are saved to:
- Sysbench: `results/sysbench/manager.txt`, `worker1.txt`, `worker2.txt`
- Benchmarks: `benchmark_results.json`
- Infrastructure: `infrastructure_info.json`

## Cleanup

```bash
python cleanup.py
```

This removes all AWS resources created by the deployment.

## Key Files

| File | Purpose |
|------|---------|
| `deploy_all.sh` | Main orchestration script |
| `config.py` | Configuration (regions, instance types, credentials) |
| `infrastructure.py` | AWS infrastructure creation (boto3) |
| `deploy_mysql.py` | MySQL installation, replication, sysbench |
| `deploy_apps.py` | Proxy/Gatekeeper deployment as systemd services |
| `proxy.py` | Proxy implementation (Flask) |
| `gatekeeper.py` | Gatekeeper implementation (Flask) |
| `benchmark.py` | Performance benchmarking (6000 requests) |
| `cleanup.py` | Resource cleanup |

```
