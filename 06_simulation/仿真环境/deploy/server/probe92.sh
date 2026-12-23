#!/usr/bin/env bash
echo ===CPU_EN===
LANG=C lscpu | grep -E 'Model name|^CPU\(s\)|Socket\(s\)|Core\(s\) per socket|Thread\(s\) per core|NUMA node\(s\)|Model:' | head -8
echo ===PHYS_DISKS===
lsblk -d -o NAME,SIZE,MODEL,ROTA,TYPE 2>/dev/null | grep -E 'sd[a-z]|nvme' | head -8
echo ===DOCKER_DF===
docker system df 2>/dev/null
echo ===DONE===
