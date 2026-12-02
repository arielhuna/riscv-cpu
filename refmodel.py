#!/usr/bin/env python3
"""RV32I reference model (instruction-set simulator) for riscv-cpu."""

MASK = 0xFFFFFFFF          # registers hold 0 .. 0xFFFFFFFF (unsigned)


def sext(value, bits):
    """Sign-extend the low `bits` bits of value: 0xFFD, 12 -> -3."""
    value &= (1 << bits) - 1          # keep only the low bits
    if value >> (bits - 1):           # sign bit set?
        return value - (1 << bits)
    return value

def decode(instr):
    """Split an instruction into its fields (like instr[11:7] in the RTL)."""
    opcode = instr & 0x7F                 # instr[6:0]
    rd     = (instr >> 7) & 0x1F          # instr[11:7]
    funct3 = (instr >> 12) & 0x7          # instr[14:12]
    rs1    = (instr >> 15) & 0x1F          # instr[19:15]
    rs2    = (instr >> 20) & 0x1F          # instr[24:20]
    funct7 = instr >> 25                  # instr[31:25]
    return opcode, rd, funct3, rs1, rs2, funct7

def immediates(instr):
    """All five immediate formats (like immgen.sv); the decoder picks the one it needs."""
    imm_i = sext(instr >> 20, 12)                                         # [31:20]
    imm_s = sext(((instr >> 25) << 5) | (instr >> 7) & 0x1F, 12)                         # [31:25] [11:7]
    imm_b = sext(((instr >> 31) << 12) | (((instr >> 7) & 1) << 11) |
                 (((instr >> 25) & 0x3F) << 5) | (((instr >> 8) & 0xF) << 1), 13)
    imm_u = instr & 0xFFFFF000                                                    # [31:12], low 12 bits = 0
    imm_j = sext(((instr >> 31) << 20) | (((instr >> 12) & 0xFF) << 12) |
                 (((instr >> 20) & 1) << 11) | (((instr >> 21) & 0x3FF) << 1), 21)
    return imm_i, imm_s, imm_b, imm_u, imm_j

def alu(funct3, alt, a, b):
    """R-type and I-type ALU. a, b are unsigned 32-bit; alt = instr[30] (SUB / SRA)."""
    sh = b & 0x1F                                       # shift amount = low 5 bits
    if   funct3 == 0: r = a - b if alt else a + b       # ADD / SUB
    elif funct3 == 1: r = a << sh                       # SLL
    elif funct3 == 2: r = 1 if sext(a, 32) < sext(b,32) else 0      # SLT  (signed)
    elif funct3 == 3: r = 1 if (a < b) else 0                       # SLTU (unsigned)
    elif funct3 == 4: r = a ^ b                       # XOR
    elif funct3 == 5: r = (sext(a, 32) >> sh) if alt else a >> sh   # SRA / SRL
    elif funct3 == 6: r = a | b                         # OR
    else:             r = a & b                         # AND
    return r & MASK


def load_hex(path):
    """Read a .hex file (one 32-bit word per line, comments after //) into a list of ints."""
    words = []
    with open(path) as f:
        for line in f:
            line = line.split("//")[0].strip()    # drop the comment and spaces
            if line == "":                              # skip empty lines
                continue
            words.append(int(line, 16))         # hex text -> number
    return words

def load(mem, addr, size, signed):
    """Read 1, 2 or 4 bytes (little-endian) like LB/LH/LW; signed = LB/LH, else LBU/LHU."""
    addr &= 0x3FF                                         # 1024-byte dmem, like addr[9:0]
    value = int.from_bytes(mem[addr:addr + size], "little")   # bytes -> number, low byte first
    if signed:
        value = sext(value, size*8)                         # how many bits did we read?
    return value & MASK


def store(mem, addr, size, value):
    """Write the low 1, 2 or 4 bytes of value (little-endian) like SB/SH/SW."""
    addr &= 0x3FF
    value &= (1 << size * 8) - 1                              # keep only the bytes we store
    mem[addr:addr + size] = value.to_bytes(size, "little")    # number -> bytes, low byte first



def taken(funct3, a, b):
    """Branch condition, like br_cond in cpu.sv. a = rs1, b = rs2 (unsigned 32-bit)."""
    lt  = sext(a, 32) < sext(b,32)                         # signed   a < b  (BLT)
    ltu = a < b                         # unsigned a < b  (BLTU)
    if   funct3 == 0: return a == b    # BEQ
    elif funct3 == 1: return a != b    # BNE
    elif funct3 == 4: return lt        # BLT
    elif funct3 == 5: return not lt    # BGE
    elif funct3 == 6: return ltu       # BLTU
    elif funct3 == 7: return not ltu   # BGEU
    return False









if __name__ == "__main__":
    tests = [                                           # (funct3, alt, a, b, expected)
        (0, 1, 5, 8, 0xFFFFFFFD),                       # SUB:  5 - 8
        (1, 0, 1, 33, 0x00000002),                      # SLL:  only b[4:0] = 1 counts
        (2, 0, 0xFFFFFFFD, 5, 1),                       # SLT:  -3 < 5
        (3, 0, 0xFFFFFFFD, 5, 0),                       # SLTU: 0xFFFFFFFD < 5? no
        (4, 0, 0xF0F0, 0x0FF0, 0xFF00),                 # XOR
        (5, 1, 0x80000000, 4, 0xF8000000),              # SRA:  sign bit copied
        (5, 0, 0x80000000, 4, 0x08000000),              # SRL:  zeros shifted in
    ]
    for f3, alt, a, b, exp in tests:
        got = alu(f3, alt, a, b)
        print(f"f3={f3} alt={alt}  got {got:08X}  {'ok' if got == exp else f'WRONG, exp {exp:08X}'}")


    prog = load_hex("programs/test_sort.hex")
    print(len(prog), f"{prog[0]:08X}")


    mem = bytearray(1024)
    mem[64:68] = bytes([0x78, 0x56, 0x34, 0xF2])          # SW 0xF2345678 to address 64
    for addr, size, signed, exp in [                      # (addr, size, signed, expected)
        (64, 4, False, 0xF2345678),                       # LW
        (64, 1, True,  0x00000078),                       # LB:  0x78, sign bit 0
        (67, 1, True,  0xFFFFFFF2),                       # LB:  0xF2, sign bit 1
        (67, 1, False, 0x000000F2),                       # LBU: no extension
        (66, 2, True,  0xFFFFF234),                       # LH:  bytes 66,67
    ]:
        got = load(mem, addr, size, signed)
        print(f"load {addr} {size}  got {got:08X}  {'ok' if got == exp else f'WRONG, exp {exp:08X}'}")


    store(mem, 128, 4, 0x12345678)                        # SW
    store(mem, 129, 1, 0x123456AB)                        # SB: only 0xAB
    store(mem, 130, 2, 0xCAFEBEEF)                        # SH: only 0xBEEF
    got = load(mem, 128, 4, False)
    print(f"store  got {got:08X}  {'ok' if got == 0xBEEFAB78 else 'WRONG, exp BEEFAB78'}")



    for f3, a, b, exp in [                                # (funct3, rs1, rs2, expected)
        (0, 7, 7, True),                                  # BEQ  7 == 7
        (1, 7, 7, False),                                 # BNE  7 != 7
        (4, 0xFFFFFFFD, 5, True),                         # BLT  -3 < 5
        (5, 5, 5, True),                                  # BGE  5 >= 5 (equal counts)
        (6, 0xFFFFFFFD, 5, False),                        # BLTU 0xFFFFFFFD < 5? no
        (7, 0xFFFFFFFD, 5, True),                         # BGEU
    ]:
        got = taken(f3, a, b)
        print(f"taken f3={f3}  got {got}  {'ok' if got == exp else 'WRONG'}")