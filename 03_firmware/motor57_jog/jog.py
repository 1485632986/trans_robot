"""Interactive single-motor desk tester for a fixed CH343 board. No automatic motion."""
import re, sys, time
import serial
from serial.tools import list_ports

def port_name():
    ports=[v.device for v in list_ports.comports()
           if (v.vid,v.pid,(v.serial_number or '').upper())==(0x1A86,0x55D3,'5D68165643')]
    if len(ports)!=1:
        raise SystemExit('未找到唯一匹配的 CH343 (5D68165643)。请核实板卡和 USB 数据线，勿接雷达口。')
    return ports[0]

def idle(s):
    s.reset_input_buffer()
    s.write(b'\nREADY?\n')
    end=time.monotonic()+0.65
    while time.monotonic()<end:
        match=re.fullmatch(rb'J57 ([0-9a-f]{8}) IDLE\n',s.readline())
        if match:
            return match[1]
    raise RuntimeError('未收到专用点动固件的空闲回复，请核对 COM 口和固件。')

def once(s,cmd):
    if cmd not in ('pu','dr','a40','b40','a400','b400'):
        raise ValueError('未知动作')
    token=idle(s)
    s.write(b'J57 '+token+b' '+cmd.encode('ascii')+b'\n')
    try:
        if s.readline()!=b'RUNNING\n':
            raise RuntimeError('未收到起动回复。')
        start=time.monotonic()
        while time.monotonic()-start<6.2:
            s.write(b'k')
            line=s.readline()
            if line:
                if line==b'DONE '+(cmd[1:].encode('ascii') if cmd[0] in 'ab' else b'0')+b'\n':
                    print('完成，输出已回到空闲。',line.decode().strip(),'（仅记录输出，不代表轴转过的角度）')
                    return
                raise RuntimeError('动作中断或响应异常 '+repr(line))
        raise RuntimeError('等待结束超时。')
    finally:
        s.write(b'!\n')

def main():
    if sys.argv[1:] not in (['test'],['jog']):
        raise SystemExit('运行 python jog.py test 测电平，或 python jog.py jog 进行点动。')
    test=sys.argv[1]=='test'
    allowed=('pu','dr') if test else ('a40','b40','a400','b400')
    print('确认电机动力已切断。'+('拔掉整个电机插头，只测光耦板输出。' if test else '固定裸轴，手离开轴，确认光耦及急停测试已通过。'))
    if input('输入 OFF 确认当前动力已切断 > ').strip()!='OFF': return
    s=serial.Serial(port=None,baudrate=115200,timeout=.035,write_timeout=.1)
    s.dtr=s.rts=False
    s.port=port_name()
    with s:
        time.sleep(1.6)
        idle(s)
        print('已连接',s.port,'。先给光耦输出侧供 5 V。')
        print('电机保持断开，pu 或 dr 使对应通道有效 5 秒。' if test else
              '核对接线后再接通 24 V。a/b 代表两个方向，急停只能切动力，按下后禁止立即复位。')
        print('空闲不发脉冲。停止脉冲后仍可能有保持力。异常先按硬件急停。')
        short=set()
        while True:
            cmd=input(' / '.join(allowed)+' / q 退出 > ').strip()
            if cmd=='q':
                if input('关动力，关光耦 5 V 后输入 OFF 退出 > ').strip()=='OFF': break
                continue
            if cmd not in allowed: continue
            if cmd.endswith('400') and short!={'a40','b40'}:
                print('先在本次会话中依次完成 a40 和 b40。')
                continue
            if input('确认本次 '+cmd+'，输入 GO 执行一次，回车取消 > ').strip()!='GO': continue
            once(s,cmd)
            if cmd.endswith('40'): short.add(cmd)
if __name__=='__main__':
    try: main()
    except (OSError,RuntimeError,KeyboardInterrupt,EOFError) as e:
        sys.exit('立即切断动力。保持急停，确认输出已停止后再检查。'+str(e))
