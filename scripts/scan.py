from pymodbus.client import ModbusTcpClient

IP = "192.168.0.22"
client = ModbusTcpClient(IP, port=502, timeout=3)
client.connect()

print("Forbundet – scanner efter 65 / 650 ...\n")

# Scan flere områder
ranges = [
    (0, 100),
    (100, 100),
    (200, 100),
    (300, 100),
    (400, 100),
]

for start, count in ranges:
    result = client.read_holding_registers(start, count=count)
    if not result.isError():
        for i, val in enumerate(result.registers):
            print(f"*** Mulig match: Offset {start + i} = {val}")
    else:
        print(f"Fejl ved {start}: {result}")

bit_ranges = [
    (0, 100),
    (100, 100),
]

for label, read_bits in (
    ("Coil", client.read_coils),
    ("Discrete input", client.read_discrete_inputs),
):
    print(f"\n{label}s:")
    for start, count in bit_ranges:
        result = read_bits(start, count=count)
        if not result.isError():
            for i, value in enumerate(result.bits[:count]):
                print(f"{label} offset {start + i} = {int(value)}")
        else:
            print(f"Fejl ved {label.lower()} {start}: {result}")

client.close()
