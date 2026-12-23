#!/usr/bin/env bash
# probe91: full server inventory for docs/server-info.md (read-only)
echo ===HOST===
hostname
hostname -I
uptime -p
echo ===OS===
head -3 /etc/os-release
uname -r
echo ===VENDOR===
dmidecode -t system 2>/dev/null | grep -E 'Manufacturer|Product Name' | head -2
echo ===CPU===
lscpu | grep -E 'Model name|^CPU\(s\)|Socket\(s\)|Core\(s\) per socket|Thread\(s\) per core|NUMA node\(s\)' | head -6
echo ===MEM===
free -h | head -2
dmidecode -t memory 2>/dev/null | grep -E 'Maximum Capacity' | head -1
echo ===DISK===
lsblk -d -o NAME,SIZE,MODEL 2>/dev/null | grep -vE '^NAME' | head -8
df -h -x tmpfs -x devtmpfs -x overlay 2>/dev/null | head -10
echo ===GPU===
nvidia-smi --query-gpu=index,name,driver_version,memory.total --format=csv 2>/dev/null
echo ===NET_IF===
ip -4 -br addr
ip route | grep -E '^default' | head -2
echo ===LISTEN===
ss -tlnp 2>/dev/null | awk 'NR>1 {print $4" "$6}' | sort -u | head -45
echo ===DOCKER===
docker --version
docker compose version 2>/dev/null | head -1
docker ps --format '{{.Names}} | {{.Image}} | {{.Status}} | {{.Ports}}'
docker ps -a --format '{{.Names}} | {{.Image}} | {{.Status}}' | grep -viE 'dc-(mqtt|gateway|media|sim-core)'
docker images --format '{{.Repository}}:{{.Tag}} | {{.Size}}' | head -10
echo ===NET_DOCKER===
NET=$(docker network ls --format '{{.Name}}' | grep -i simnet | head -1)
echo "simnet=$NET"
docker network inspect "$NET" --format 'subnet={{range .IPAM.Config}}{{.Subnet}} gw={{.Gateway}}{{end}}'
for c in dc-mqtt dc-gateway dc-media dc-sim-core; do
  IP=$(docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' $c 2>/dev/null)
  echo "$c -> $IP"
done
docker inspect -f '{{.HostConfig.Runtime}}' dc-sim-core 2>/dev/null
echo ===SIMCORE_SW===
docker exec dc-sim-core bash -lc 'source /opt/ros/humble/setup.bash >/dev/null 2>&1; echo ROS_DISTRO=$ROS_DISTRO; python3 --version' 2>/dev/null
docker exec dc-sim-core bash -lc 'gzserver --version 2>/dev/null | head -1'
docker exec dc-sim-core bash -lc 'ffmpeg -version 2>/dev/null | head -1'
docker exec dc-gateway python3 -c "import fastapi,uvicorn; print('fastapi',fastapi.__version__,'uvicorn',uvicorn.__version__)" 2>/dev/null
docker exec dc-gateway python3 --version 2>/dev/null
docker exec dc-mqtt mosquitto -h 2>/dev/null | head -1
echo ===DEPLOY_LAYOUT===
ls /opt/inspection-sim 2>/dev/null
ls /opt/inspection-sim/deploy 2>/dev/null | head -10
echo ===DONE===
