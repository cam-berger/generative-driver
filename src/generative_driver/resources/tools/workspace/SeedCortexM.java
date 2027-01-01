// Seed a Cortex-M raw image from its own vector tables, without external symbols.
// Arguments: the address of each vector table, one per argument; with none, the table at the image's first byte.
// Every non-zero odd entry of a table that points inside the image is seeded, by the rule of
// kit_analysis.vector_seeds: the table ends before the lowest handler it names after itself, at the first non-zero
// even word past the 16 system vectors, or after 496 entries.
// @category Analysis
import ghidra.app.script.GhidraScript;
import ghidra.program.model.address.Address;
import ghidra.program.model.address.AddressSpace;
import ghidra.program.model.mem.Memory;
import ghidra.program.model.mem.MemoryBlock;
import ghidra.program.model.lang.Register;
import java.math.BigInteger;

public class SeedCortexM extends GhidraScript {
    private static final int MAX_VECTORS = 496;
    private static final int SYSTEM_VECTORS = 16;

    @Override
    public void run() throws Exception {
        Register thumb = currentProgram.getRegister("TMode");
        if (thumb == null) {
            throw new IllegalArgumentException("Cortex-M Thumb register unavailable");
        }
        Address base = currentProgram.getMinAddress();
        AddressSpace space = base.getAddressSpace();
        String[] named = getScriptArgs();
        if (named.length == 0) {
            seedTable(base, thumb);
        }
        for (String text : named) {
            seedTable(space.getAddress(Long.decode(text)), thumb);
        }
    }

    private boolean inImage(Address entry) {
        MemoryBlock block = currentProgram.getMemory().getBlock(entry);
        return block != null && block.isInitialized() && block.contains(entry.add(1));
    }

    private void seedTable(Address table, Register thumb) throws Exception {
        Memory memory = currentProgram.getMemory();
        AddressSpace space = table.getAddressSpace();
        MemoryBlock block = memory.getBlock(table);
        if (block == null || !block.isInitialized()) {
            throw new IllegalArgumentException("Vector table " + table + " is not in the image");
        }
        long start = table.getOffset();
        long end = Math.min(block.getEnd().getOffset() + 1, start + 4L * MAX_VECTORS);
        for (int index = 1; start + 4L * index + 4 <= end; index++) {
            long value = Integer.toUnsignedLong(memory.getInt(table.add(4L * index)));
            if (index == 1 && (value & 1) != 1) {
                throw new IllegalArgumentException("Reset vector must select Thumb mode");
            }
            if ((value & 1) == 1) {
                Address entry = space.getAddress(value & ~1L);
                if (!inImage(entry)) {
                    if (index == 1) {
                        throw new IllegalArgumentException("Reset vector must address mapped executable bytes");
                    }
                    continue;
                }
                if (entry.getOffset() > start) {
                    end = Math.min(end, entry.getOffset());
                }
                seed(entry, index, thumb);
            } else if (value != 0 && index >= SYSTEM_VECTORS) {
                break;
            }
        }
    }

    private void seed(Address entry, int index, Register thumb) throws Exception {
        boolean reset = index == 1;
        MemoryBlock block = currentProgram.getMemory().getBlock(entry);
        if (!block.isExecute()) {
            if (reset) {
                throw new IllegalArgumentException("Reset vector must address mapped executable bytes");
            }
            return;
        }
        if (getFunctionAt(entry) != null) {
            return;
        }
        // Code read before may have reached this handler already: other code calls it, or runs past its own end into
        // it, as behind a call that never returns. The context cannot be set where an instruction stands.
        if (getInstructionAt(entry) == null) {
            // The table says where the handler begins, so what was read across its first instruction is undone, and no
            // more: the next handler may stand right behind. A first half of 0xE800 or more begins one of 4 bytes.
            clearListing(entry, entry.add((getShort(entry) & 0xFFFF) < 0xE800 ? 1 : 3));
            currentProgram.getProgramContext().setValue(thumb, entry, entry, BigInteger.ONE);
        }
        if (reset) {
            addEntryPoint(entry);
        }
        boolean made = disassemble(entry) && createFunction(entry, reset ? null : "vector_" + index) != null;
        if (!made) {
            if (reset) {
                throw new IllegalStateException("Reset vector did not yield an executable entry");
            }
            println("SeedCortexM: vector " + index + " at " + entry + " did not yield a function");
            return;
        }
    }
}
