"""Write only the known factory application slot on the project's recorded board."""
import sys, subprocess, tempfile, hashlib
from pathlib import Path
from jog import port_name

ROOT=Path(__file__).resolve().parent
JOG=ROOT/'motor57_jog.bin'
OLD=ROOT/'bench-011.bin'
BOOT='12e4172ed569e4d47322a814a1bbd45ae7f58ac5d2cca63a35bc75ac4f8566e8'
PART='7f00b6c042a89b15b0cac534f82ed988caf29278ff5700b0c511eb1b5bb7c820'
ORIG='2abfa6765f7c7a1d25ac0a16b0378058bfc3eff88c79ecd2dbee29c809b2b3a7'
NEW='2ddef10e0897845ae6881f3db2cbe7e9fd685d4a45ee9260bacc9e1ee4bcd380'
def digest(buf):
    return hashlib.sha256(buf).hexdigest()
def identify(img):
    if len(img)!=0x110000 or digest(img[:18736])!=BOOT or digest(img[0x8000:0x8c00])!=PART:
        raise SystemExit('引导程序或分区与已验收的板不符，停止。')
    for path,h in ((OLD,ORIG),(JOG,NEW)):
        data=path.read_bytes()
        if not (0<len(data)<=0x100000 and digest(data)==h):
            raise SystemExit('软件包校验失败，请重新解压。')
    for path in (JOG,OLD):
        if img[0x10000:].startswith(path.read_bytes()): return path
    return None

def main():
    if sys.argv[1:] not in (['install'],['restore']):
        sys.exit('python flash.py install  安装点动程序\npython flash.py restore  恢复 0.1.1-bench')
    port=port_name()
    target=JOG if sys.argv[1]=='install' else OLD
    print(port,'目标',target.name,'仅用于 CH343 5D68165643 对应的原 ESP32-S3。')
    print('请先断开动力、光耦和所有排针，只保留电脑到板上 COM 的 USB 线，关闭串口工具。')
    if input('确认后输入 USB > ').strip()!='USB': return
    def tool(*args):
        if port!=port_name(): raise SystemExit('端口已改变，停止。')
        subprocess.run([sys.executable,'-m','esptool','--chip','esp32s3','--port',port,
                        '--baud','460800',*map(str,args)],check=True)
    with tempfile.TemporaryDirectory() as d:
        fn=Path(d)/'read.bin'
        tool('read-flash','0','0x110000',fn)
        image=fn.read_bytes()
        current=identify(image)
        if current==target:
            print('已是目标版本，无需写入。')
            return
        if current is None and target==JOG:
            raise SystemExit('当前程序与所记录的原版本不符，停止。')
        tool('read-flash','0','0x110000',fn)
        if image!=fn.read_bytes():
            raise SystemExit('两次读取不一致，停止。')
        backup=ROOT/'backups'/(digest(image)+'.bin')
        backup.parent.mkdir(exist_ok=True)
        if not backup.exists():
            with backup.open('xb') as out: out.write(image)
        if backup.read_bytes()!=image: raise SystemExit('备份检查失败，停止。')
        print('已保存前 0x110000 字节，包含原应用分区。保存在本机，勿外传。',backup)
        if current is None:
            print('当前应用无法识别。只在点动写入中断且确实要恢复台架固件时继续。')
            if input('输入 RECOVER 允许恢复 > ').strip()!='RECOVER': return
        if input('确认只写 0x10000 应用镜像，输入 WRITE > ').strip()!='WRITE': return
        if digest(target.read_bytes())!=(ORIG if target==OLD else NEW): sys.exit('文件已变更，停止。')
        tool('write-flash','0x10000',target)
        tool('verify-flash','0x10000',target)
        print('写入并校验成功',target.name,'。断开 USB 后再接线。')

if __name__=='__main__':
    try: main()
    except (subprocess.CalledProcessError,OSError,KeyboardInterrupt,EOFError) as ex:
        sys.exit('操作未完成，保持外设和动力断开，检查端口或运行 restore。'+str(ex))
