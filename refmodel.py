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
            if line == "":                        # skip empty lines
                continue
            words.append(int(line, 16))           # hex text -> number
    return words

def load(mem, addr, size, signed):
    """Read 1, 2 or 4 bytes (little-endian) like LB/LH/LW; signed = LB/LH, else LBU/LHU."""
    addr &= 0x3FF                                         # 1024-byte dmem, like addr[9:0]
    value = int.from_bytes(mem[addr:addr + size], "little")   # bytes -> number, low byte first
    if signed:
        value = sext(value, size * 8)                     # bytes -> bits
    return value & MASK


def store(mem, addr, size, value):
    """Write the low 1, 2 or 4 bytes of value (little-endian) like SB/SH/SW."""
    addr &= 0x3FF
    value &= (1 << size * 8) - 1                          # keep only the bytes we store
    mem[addr:addr + size] = value.to_bytes(size, "little")  # number -> bytes, low byte first


def taken(funct3, a, b):
    """Branch condition, like br_cond in cpu.sv. a = rs1, b = rs2 (unsigned 32-bit)."""
    lt  = sext(a, 32) < sext(b, 32)   # signed   a < b  (BLT)
    ltu = a < b                       # unsigned a < b  (BLTU)
    if   funct3 == 0: return a == b    # BEQ
    elif funct3 == 1: return a != b    # BNE
    elif funct3 == 4: return lt        # BLT
    elif funct3 == 5: return not lt    # BGE
    elif funct3 == 6: return ltu       # BLTU
    elif funct3 == 7: return not ltu   # BGEU
    return False


# ---------- One instruction ----------

OP_LUI, OP_AUIPC, OP_JAL, OP_JALR = 0x37, 0x17, 0x6F, 0x67
OP_BRANCH, OP_LOAD, OP_STORE, OP_IMM, OP_R = 0x63, 0x03, 0x23, 0x13, 0x33
TOHOST = 0x3FC                                            # last dmem word: test finished when != 0


def step(x, pc, imem, mem):
    """Execute one instruction. x = list of 32 registers (changed in place); returns the next pc."""
    # Fetch + Decode
    instr = imem[(pc >> 2) % len(imem)]                   # word index, like addr[11:2]
    opcode, rd, funct3, rs1, rs2, funct7 = decode(instr)
    imm_i, imm_s, imm_b, imm_u, imm_j = immediates(instr)
    a, b = x[rs1], x[rs2]                                 # rs1_data, rs2_data
    next_pc = (pc + 4) & MASK                             # default, like pc_plus4
    result = None                                         # value for rd; None = no write

    # Execute / Memory
    if opcode == OP_R:
        result = alu(funct3, funct7 == 0x20, a, b)
    elif opcode == OP_IMM:
        alt = funct3 == 5 and funct7 == 0x20              # True only for SRAI (ADDI -3 is not SUB!)
        result = alu(funct3, alt, a, imm_i & MASK)        # imm as unsigned 32-bit, like immgen
    elif opcode == OP_LOAD:
        size   = 1 << (funct3 & 3)                        # LB/LBU 1, LH/LHU 2, LW 4
        signed = funct3 < 4                               # LBU = 4, LHU = 5
        result = load(mem, a + imm_i, size, signed)
    elif opcode == OP_STORE:
        store(mem, a + imm_s, 1 << funct3, b)             # SB 1, SH 2, SW 4; no rd
    elif opcode == OP_BRANCH:
        if taken(funct3, a, b):
            next_pc = (pc + imm_b) & MASK                 # pc_target
    elif opcode == OP_JAL:
        result  = next_pc                                 # rd = pc + 4
        next_pc = (pc + imm_j) & MASK
    elif opcode == OP_JALR:
        result  = next_pc                                 # rd = pc + 4 (read a before writing rd)
        next_pc = (a + imm_i) & MASK & ~1                 # bit 0 cleared
    elif opcode == OP_LUI:
        result = imm_u                                    # rd = imm << 12
    elif opcode == OP_AUIPC:
        result = pc + imm_u                               # rd = pc + (imm << 12)
    else:
        raise ValueError(f"unknown instruction {instr:08X} at pc {pc:#x}")

    # Write back
    if result is not None and rd != 0:                    # x0 stays 0
        x[rd] = result & MASK
    return next_pc


# ---------- Whole program ----------

def run(imem, mem, max_steps):
    """Run until tohost != 0, a 'j self' loop (done: JAL x0, done) or max_steps. Returns (x, pc, steps)."""
    x, pc = [0] * 32, 0
    for steps in range(1, max_steps + 1):
        new_pc = step(x, pc, imem, mem)
        if load(mem, TOHOST, 4, False) != 0:              # program reported it is finished
            return x, new_pc, steps
        if new_pc == pc:                                  # jumped to itself: done
            return x, pc, steps
        pc = new_pc
    return x, pc, max_steps


def self_test():
    """Unit tests of every function (python refmodel.py --test)."""
    ok = True
    def check(name, got, exp):
        nonlocal ok
        if got != exp:
            ok = False
            print(f"WRONG {name}: got {got}, exp {exp}")

    for f3, alt, a, b, exp in [                           # (funct3, alt, a, b, expected)
        (0, 1, 5, 8, 0xFFFFFFFD),                         # SUB:  5 - 8
        (1, 0, 1, 33, 0x00000002),                        # SLL:  only b[4:0] = 1 counts
        (2, 0, 0xFFFFFFFD, 5, 1),                         # SLT:  -3 < 5
        (3, 0, 0xFFFFFFFD, 5, 0),                         # SLTU: 0xFFFFFFFD < 5? no
        (4, 0, 0xF0F0, 0x0FF0, 0xFF00),                   # XOR
        (5, 1, 0x80000000, 4, 0xF8000000),                # SRA:  sign bit copied
        (5, 0, 0x80000000, 4, 0x08000000),                # SRL:  zeros shifted in
    ]:
        check(f"alu f3={f3} alt={alt}", alu(f3, alt, a, b), exp)

    mem = bytearray(1024)
    mem[64:68] = bytes([0x78, 0x56, 0x34, 0xF2])          # SW 0xF2345678 to address 64
    for addr, size, signed, exp in [                      # (addr, size, signed, expected)
        (64, 4, False, 0xF2345678),                       # LW
        (64, 1, True,  0x00000078),                       # LB:  0x78, sign bit 0
        (67, 1, True,  0xFFFFFFF2),                       # LB:  0xF2, sign bit 1
        (67, 1, False, 0x000000F2),                       # LBU: no extension
        (66, 2, True,  0xFFFFF234),                       # LH:  bytes 66,67
    ]:
        check(f"load {addr} {size}", load(mem, addr, size, signed), exp)

    store(mem, 128, 4, 0x12345678)                        # SW
    store(mem, 129, 1, 0x123456AB)                        # SB: only 0xAB
    store(mem, 130, 2, 0xCAFEBEEF)                        # SH: only 0xBEEF
    check("store", load(mem, 128, 4, False), 0xBEEFAB78)

    for f3, a, b, exp in [                                # (funct3, rs1, rs2, expected)
        (0, 7, 7, True), (1, 7, 7, False),                # BEQ, BNE
        (4, 0xFFFFFFFD, 5, True), (5, 5, 5, True),        # BLT -3 < 5, BGE equal
        (6, 0xFFFFFFFD, 5, False), (7, 0xFFFFFFFD, 5, True),  # BLTU, BGEU
    ]:
        check(f"taken f3={f3}", taken(f3, a, b), exp)

    prog = [0x00500293, 0xFFD00313, 0x006283B3, 0x40628433,   # addi t0,5 / addi t1,-3 / add t2 / sub s0
            0x40135493, 0x01C35513, 0xFFF2B593]               # srai s1,t1,1 / srli a0,t1,28 / sltiu a1,t0,-1
    x, pc = [0] * 32, 0
    for _ in prog:
        pc = step(x, pc, prog, mem)
    for r, exp in [(5, 5), (6, 0xFFFFFFFD), (7, 2), (8, 8), (9, 0xFFFFFFFE), (10, 0xF), (11, 1)]:
        check(f"step x{r}", x[r], exp)
    check("step pc", pc, 0x1C)

    print("PASSED: self-test" if ok else "FAILED: self-test")


if __name__ == "__main__":
    import argparse
    p = argparse.ArgumentParser(description="RV32I reference model for riscv-cpu")
    p.add_argument("hex", nargs="?", help="program (.hex), e.g. programs/test_sort.hex")
    p.add_argument("--data", help="initial dmem (.hex, one word per line), e.g. rvtests/hex/add.data.hex")
    p.add_argument("--sig", nargs=2, metavar=("ADDR", "N"), help="print N words from ADDR, e.g. --sig 0x200 8")
    p.add_argument("--regs", action="store_true", help="print all non-zero registers")
    p.add_argument("--max", type=int, default=100000, help="maximum instructions (default 100000)")
    p.add_argument("--test", action="store_true", help="run the unit self-test")
    args = p.parse_args()

    if args.test or not args.hex:
        self_test()
        raise SystemExit

    imem = load_hex(args.hex)
    imem += [0x00000013] * (1024 - len(imem))             # fill with NOP, like a 1024-word imem
    mem = bytearray(1024)
    if args.data:
        for i, w in enumerate(load_hex(args.data)[:256]):
            store(mem, 4 * i, 4, w)

    x, pc, steps = run(imem, mem, args.max)
    tohost = load(mem, TOHOST, 4, False)
    print(f"steps = {steps}  pc = {pc:#x}  tohost = {tohost}")
    if args.regs:
        for r in range(1, 32):
            if x[r]:
                print(f"x{r:<2} = {x[r]:08X}")
    if args.sig:
        addr, n = int(args.sig[0], 0), int(args.sig[1])
        for i in range(n):
            print(f"{load(mem, addr + 4 * i, 4, False):08X}")