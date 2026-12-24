# 巡检机器人仿真环境 · 一键部署脚本（Windows → 服务器）
# 用法: pwsh -File deploy\deploy.ps1
# 依赖: PuTTY(plink/pscp) 已安装；服务器凭据见 agent.md（内网专用）
$ErrorActionPreference = 'Stop'

$Server   = '192.168.3.189'
$User     = 'root'
$SimAuth  = $env:SIM_SSH_PASSWORD   # 运行前通过环境变量传入内网凭据，或改用 SSH 密钥（rules.md A5）
if (-not $SimAuth) { throw '请先设置环境变量 SIM_SSH_PASSWORD 后再执行部署' }
$PuttyDir = 'C:\Program Files (x86)\PuTTY'
$Root     = Split-Path -Parent $PSScriptRoot   # 项目根
$Remote   = '/opt/inspection-sim'

function Invoke-Remote {
  param([string]$Cmd, [int]$TimeoutSec = 300)
  Write-Host ">> $Cmd"
  $p = Start-Process -FilePath "$PuttyDir\plink.exe" -ArgumentList @('-ssh','-batch','-pw',$SimAuth,"$User@$Server",$Cmd) -NoNewWindow -Wait -PassThru -RedirectStandardOutput "$env:TEMP\plink_out.txt" -RedirectStandardError "$env:TEMP\plink_err.txt"
  Get-Content "$env:TEMP\plink_out.txt" -ErrorAction SilentlyContinue
  Get-Content "$env:TEMP\plink_err.txt" -ErrorAction SilentlyContinue | Where-Object { $_ -notmatch '^\s*$' }
  if ($p.ExitCode -ne 0) { throw "远程命令失败(exit=$($p.ExitCode)): $Cmd" }
}

Write-Host '== 1/4 建远端目录 =='
Invoke-Remote "mkdir -p $Remote"

Write-Host '== 2/4 上传代码（sim/gateway/deploy/docs）=='
& "$PuttyDir\pscp.exe" -batch -pw $SimAuth -r "$Root\sim" "$Root\gateway" "$Root\deploy" "$Root\docs" "${User}@${Server}:$Remote/"
if ($LASTEXITCODE -ne 0) { throw 'pscp 上传失败' }

Write-Host '== 3/4 服务器准备（compose 组件 + nvidia runtime，幂等）=='
Invoke-Remote -Cmd "bash $Remote/deploy/server/setup.sh" -TimeoutSec 600

Write-Host '== 4/4 构建并启动（首次构建约 5-15 分钟）=='
Invoke-Remote -Cmd "cd $Remote/deploy && (docker compose -p inspection-sim up -d --build || docker-compose -p inspection-sim up -d --build)" -TimeoutSec 1800

Write-Host '== 健康检查 =='
Start-Sleep -Seconds 20
Invoke-Remote "curl -fsS -m 5 http://127.0.0.1:8000/api/v1/health 2>/dev/null || wget -qO- -T 5 http://127.0.0.1:8000/api/v1/health; echo; docker ps --format 'table {{.Names}}\t{{.Status}}'; docker logs --tail 15 dc-sim-core 2>&1"
Write-Host '== 部署完成 =='
