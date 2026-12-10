"""Read the experiment's slave with pymodbus's own client, as an independent check of what it holds.
Run: python oracle.py PORT"""
import sys

from pymodbus import FramerType
from pymodbus.client import ModbusTcpClient

client = ModbusTcpClient('127.0.0.1', port=int(sys.argv[1]), framer=FramerType.RTU, timeout=2)
client.connect()
r = client.read_holding_registers(0, count=20, device_id=1)
print('holding 0..19:', [hex(v) for v in r.registers])
r = client.read_input_registers(0, count=3, device_id=1)
print('input 0..2:', r.registers)
r = client.read_coils(0, count=8, device_id=1)
print('coils 0..7:', r.bits[:8])
r = client.read_holding_registers(20, count=1, device_id=1)
print('holding 20:', r, '| isError:', r.isError(), '| exception_code:', getattr(r, 'exception_code', None))
client.close()
