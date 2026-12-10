"""An independent Modbus slave for the experiment: pymodbus serving RTU frames over a TCP socket.

Unit 1. Holding registers at wire addresses 0..19, input registers 0..9, coils 0..7. Anything else answers
exception 02 (illegal data address). Run: python slave.py PORT
"""
import asyncio
import struct
import sys

from pymodbus import FramerType
from pymodbus.datastore import ModbusDeviceContext, ModbusSequentialDataBlock, ModbusServerContext
from pymodbus.server import StartAsyncTcpServer


def words(fmt, value):
    raw = struct.pack(fmt, value)
    return [int.from_bytes(raw[i:i + 2], 'big') for i in range(0, len(raw), 2)]


def build():
    holding = [0] * 20
    holding[0] = 0x1234          # device type
    holding[1] = 0x0102          # firmware version 1.2
    holding[2] = 250             # setpoint, tenths of a degree, writable
    abcd = words('>f', 21.5)     # float32, high word first
    holding[10:12] = abcd
    holding[12:14] = abcd[::-1]  # the same float32, low word first ("word swapped", CDAB)
    holding[14:18] = words('>d', 1234.5678)  # float64 across four registers
    inputs = [215, 480, 1013, 0, 0, 0, 0, 0, 0, 0]
    coils = [True, False, True, False, False, False, False, False]
    # pymodbus maps wire address N to block address N + 1, so each block starts at 1.
    return ModbusDeviceContext(
        co=ModbusSequentialDataBlock(1, coils),
        di=ModbusSequentialDataBlock(1, [False] * 8),
        hr=ModbusSequentialDataBlock(1, holding),
        ir=ModbusSequentialDataBlock(1, inputs))


async def main(port):
    context = ModbusServerContext(devices={1: build()}, single=False)
    await StartAsyncTcpServer(context=context, address=('127.0.0.1', port), framer=FramerType.RTU)


if __name__ == '__main__':
    asyncio.run(main(int(sys.argv[1])))
