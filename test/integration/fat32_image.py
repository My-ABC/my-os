import shutil
import subprocess
from pathlib import Path

from common import IntegrationFailure, ROOT


def _short_name(filename):
    """11-byte FAT 8.3 short name. Directories and extensionless
    names (e.g. "kernel") are allowed."""
    name = filename.upper()
    base, _, extension = name.partition(".")
    try:
        short_name = base.encode("ascii").ljust(8, b" ") + \
            extension.encode("ascii").ljust(3, b" ")
    except UnicodeEncodeError as error:
        raise IntegrationFailure(f"invalid 8.3 test filename: {filename}") from error
    if len(base) > 8 or len(extension) > 3 or len(short_name) != 11:
        raise IntegrationFailure(f"test filename does not fit FAT 8.3: {filename}")
    return short_name


class _Fat32Image:
    """Minimal FAT32 writer for test/disk images: allocates cluster
    chains, maintains every FAT copy, and creates directory entries —
    including subdirectories carrying "." and ".." entries — without
    depending on mtools."""

    END_CLUSTER = 0x0FFFFFF8

    def __init__(self, image_path):
        self.path = Path(image_path)
        image = self.path.read_bytes()
        self.image = bytearray(image)
        b = self.image
        self.bytes_per_sector = int.from_bytes(b[11:13], "little")
        self.sectors_per_cluster = b[13]
        self.reserved_sectors = int.from_bytes(b[14:16], "little")
        self.fat_count = b[16]
        self.sectors_per_fat = int.from_bytes(b[36:40], "little")
        self.total_sectors = int.from_bytes(b[32:36], "little")
        if self.total_sectors == 0:
            self.total_sectors = (int.from_bytes(b[19:21], "little") *
                                  self.bytes_per_sector)
        self.root_cluster = int.from_bytes(b[44:48], "little") & 0x0FFFFFFF
        if (self.bytes_per_sector != 512 or self.sectors_per_cluster == 0
                or self.fat_count == 0):
            raise IntegrationFailure(
                "mkfs.fat produced an unsupported FAT32 image")
        self.cluster_size = self.bytes_per_sector * self.sectors_per_cluster
        self.data_start = ((self.reserved_sectors +
                            self.fat_count * self.sectors_per_fat) *
                           self.bytes_per_sector)
        self.fat_start = self.reserved_sectors * self.bytes_per_sector
        self.fat_size = self.sectors_per_fat * self.bytes_per_sector
        self.data_cluster_count = max(
            1, (self.total_sectors * self.bytes_per_sector -
                self.data_start) // self.cluster_size)

    def fat_value(self, cluster):
        offset = self.fat_start + cluster * 4
        return int.from_bytes(self.image[offset:offset + 4],
                              "little") & 0x0FFFFFFF

    def set_fat_value(self, cluster, value):
        for fat_index in range(self.fat_count):
            offset = (self.fat_start + fat_index * self.fat_size +
                      cluster * 4)
            self.image[offset:offset + 4] = value.to_bytes(4, "little")

    def free_cluster_chain(self, first_cluster):
        cluster = first_cluster
        for _ in range(self.data_cluster_count + 2):
            if cluster < 2 or cluster >= self.END_CLUSTER:
                return
            nxt = self.fat_value(cluster)
            self.set_fat_value(cluster, 0)
            cluster = nxt

    def alloc_clusters(self, count):
        free_clusters = [
            cluster for cluster in range(2, self.data_cluster_count + 2)
            if self.fat_value(cluster) == 0
        ][:count]
        if len(free_clusters) != count:
            raise IntegrationFailure(
                "no free clusters for FAT32 test executable")
        for index, cluster in enumerate(free_clusters):
            self.set_fat_value(
                cluster,
                free_clusters[index + 1] if index + 1 < len(free_clusters)
                else 0x0FFFFFFF)
        return free_clusters

    def cluster_offset(self, cluster):
        return self.data_start + (cluster - 2) * self.cluster_size

    @staticmethod
    def _entry_first_cluster(image, entry_offset):
        entry = image[entry_offset:entry_offset + 32]
        return (((entry[20] | (entry[21] << 8)) << 16) |
                int.from_bytes(entry[26:28], "little"))

    def scan_dir(self, first_cluster, short_name):
        """Walk one directory's cluster chain looking for `short_name`.
        Returns (free_slot_offset, existing_slot_offset,
        existing_first_cluster); either slot may be None."""
        free_slot_offset = None
        existing_slot_offset = None
        existing_first_cluster = 0
        cluster = first_cluster
        for _ in range(self.data_cluster_count):
            base = self.cluster_offset(cluster)
            for offset in range(0, self.cluster_size, 32):
                entry_offset = base + offset
                marker = self.image[entry_offset]
                if marker in (0x00, 0xE5):
                    if free_slot_offset is None:
                        free_slot_offset = entry_offset
                    continue
                if self.image[entry_offset + 11] == 0x0F:
                    continue
                if (bytes(self.image[entry_offset:entry_offset + 11]) ==
                        short_name):
                    existing_slot_offset = entry_offset
                    existing_first_cluster = self._entry_first_cluster(
                        self.image, entry_offset)
            if existing_slot_offset is not None:
                break
            cluster = self.fat_value(cluster)
            if cluster < 2 or cluster >= self.END_CLUSTER:
                break
        return (free_slot_offset, existing_slot_offset,
                existing_first_cluster)

    def put_file(self, dir_cluster, filename, contents):
        """Write `contents` as `filename` inside the directory whose
        cluster chain starts at `dir_cluster`, updating in place when
        the name already exists."""
        short_name = _short_name(filename)
        cluster_count = max(1, (len(contents) + self.cluster_size - 1) //
                            self.cluster_size)
        free_slot, existing_slot, existing_first = self.scan_dir(
            dir_cluster, short_name)
        if existing_slot is not None:
            self.free_cluster_chain(existing_first)
        clusters = self.alloc_clusters(cluster_count)
        for index, cluster in enumerate(clusters):
            data_offset = self.cluster_offset(cluster)
            chunk = contents[index * self.cluster_size:
                              (index + 1) * self.cluster_size]
            self.image[data_offset:data_offset + self.cluster_size] = \
                chunk.ljust(self.cluster_size, b"\0")
        slot = (existing_slot if existing_slot is not None
                else free_slot)
        if slot is None:
            raise IntegrationFailure(
                "no free directory slot for FAT32 test executable")
        entry = bytearray(self.image[slot:slot + 32])
        entry[:11] = short_name
        entry[11] = 0x20
        first_cluster = clusters[0]
        entry[20:22] = (first_cluster >> 16).to_bytes(2, "little")
        entry[26:28] = (first_cluster & 0xFFFF).to_bytes(2, "little")
        entry[28:32] = len(contents).to_bytes(4, "little")
        self.image[slot:slot + 32] = entry

    def ensure_dir(self, parent_cluster, dirname):
        """Return the first cluster of `dirname` inside `parent_cluster`,
        creating the directory (parent entry + "." / ".." cluster) when
        missing."""
        short_name = _short_name(dirname)
        free_slot, existing_slot, _ = self.scan_dir(parent_cluster,
                                                  short_name)
        if existing_slot is not None:
            if self.image[existing_slot + 11] & 0x10:
                return self._entry_first_cluster(self.image, existing_slot)
            raise IntegrationFailure(
                f"FAT32 path component is not a directory: {dirname}")
        (cluster,) = self.alloc_clusters(1)
        base = self.cluster_offset(cluster)
        self.image[base:base + self.cluster_size] = \
            b"\0" * self.cluster_size
        dot = bytearray(32)
        dot[:11] = b"." + b" " * 10
        dot[11] = 0x10
        dotdot = bytearray(32)
        dotdot[:11] = b".." + b" " * 9
        dotdot[11] = 0x10
        for entry, target in ((dot, cluster), (dotdot, parent_cluster)):
            entry[20:22] = (target >> 16).to_bytes(2, "little")
            entry[26:28] = (target & 0xFFFF).to_bytes(2, "little")
        self.image[base:base + 32] = dot
        self.image[base + 32:base + 64] = dotdot
        if free_slot is None:
            raise IntegrationFailure(
                "no free directory slot for FAT32 subdirectory")
        entry = bytearray(self.image[free_slot:free_slot + 32])
        entry[:11] = short_name
        entry[11] = 0x10
        entry[20:22] = (cluster >> 16).to_bytes(2, "little")
        entry[26:28] = (cluster & 0xFFFF).to_bytes(2, "little")
        entry[28:32] = (0).to_bytes(4, "little")
        self.image[free_slot:free_slot + 32] = entry
        return cluster

    def remove_file(self, path):
        """Delete the file at `path` (root-relative, "/" separators):
        free its cluster chain and mark the slot 0xE5. Missing paths
        and directories are ignored."""
        parts = [p for p in path.split("/") if p not in ("", ".")]
        if not parts:
            return
        dir_cluster = self.root_cluster
        for component in parts[:-1]:
            _, slot, _ = self.scan_dir(dir_cluster, _short_name(component))
            if slot is None or not (self.image[slot + 11] & 0x10):
                return
            dir_cluster = self._entry_first_cluster(self.image, slot)
        _, slot, first_cluster = self.scan_dir(dir_cluster,
                                             _short_name(parts[-1]))
        if slot is None or (self.image[slot + 11] & 0x10):
            return
        self.free_cluster_chain(first_cluster)
        self.image[slot] = 0xE5

    def save(self):
        self.path.write_bytes(self.image)


def grow_root_dir(image_path, extra_clusters):
    """Chain `extra_clusters` fresh clusters onto the root directory.
    mkfs.fat gives an empty FAT32 volume a single 512-byte root
    cluster (16 slots); the test image needs room for ~15 ELFs plus
    the boot/home directories create_shell3_test_disk adds later."""
    fs = _Fat32Image(image_path)
    last = fs.root_cluster
    while True:
        nxt = fs.fat_value(last)
        if nxt < 2 or nxt >= fs.END_CLUSTER:
            break
        last = nxt
    new_clusters = fs.alloc_clusters(extra_clusters)
    fs.set_fat_value(last, new_clusters[0])
    fs.save()


def add_root_file(image_path, filename, contents):
    fs = _Fat32Image(image_path)
    fs.put_file(fs.root_cluster, filename, contents)
    fs.save()


def add_file(image_path, path, contents):
    """Add or replace `path` (e.g. "boot/shell3.elf"), creating missing
    intermediate directories as needed."""
    fs = _Fat32Image(image_path)
    parts = [p for p in path.replace("\\", "/").split("/")
             if p not in ("", ".")]
    if not parts:
        raise IntegrationFailure("empty FAT32 path")
    dir_cluster = fs.root_cluster
    for component in parts[:-1]:
        dir_cluster = fs.ensure_dir(dir_cluster, component)
    fs.put_file(dir_cluster, parts[-1], contents)
    fs.save()


def add_disk_layout(image_path, boot_files, home_files):
    """Standard MyOS volume layout: /boot holds the kernel image and
    shell3.elf (plus any extra boot_files entries), /home holds the
    user ELFs from home_files. Sources that do not exist are skipped.
    Legacy root-level copies of the same basenames are removed so the
    layout stays clean across rebuilds."""
    fs = _Fat32Image(image_path)
    boot = fs.ensure_dir(fs.root_cluster, "boot")
    home = fs.ensure_dir(fs.root_cluster, "home")
    for arcname, src in boot_files.items():
        src_path = Path(src)
        if not src_path.is_file():
            continue
        fs.put_file(boot, arcname, src_path.read_bytes())
        fs.remove_file(arcname)
    for arcname, src in home_files.items():
        src_path = Path(src)
        if not src_path.is_file():
            continue
        fs.put_file(home, arcname, src_path.read_bytes())
        fs.remove_file(arcname)
    fs.save()


def root_file_present(image_path, filename):
    """True when the FAT32 root directory holds a live (not 0xE5-deleted)
    entry for `filename`. Used to detect disk images whose shell3.elf
    directory entry was removed after the image was created — a plain
    timestamp check cannot see that."""
    image = Path(image_path).read_bytes()
    bytes_per_sector = int.from_bytes(image[11:13], "little")
    sectors_per_cluster = image[13]
    reserved_sectors = int.from_bytes(image[14:16], "little")
    fat_count = image[16]
    sectors_per_fat = int.from_bytes(image[36:40], "little")
    total_sectors = int.from_bytes(image[32:36], "little")
    if total_sectors == 0:
        total_sectors = int.from_bytes(image[19:21], "little") * bytes_per_sector
    root_cluster = int.from_bytes(image[44:48], "little") & 0x0FFFFFFF
    if bytes_per_sector != 512 or sectors_per_cluster == 0:
        return False

    cluster_size = bytes_per_sector * sectors_per_cluster
    data_start = (reserved_sectors + fat_count * sectors_per_fat) * bytes_per_sector
    fat_start = reserved_sectors * bytes_per_sector
    fat_size = sectors_per_fat * bytes_per_sector
    data_cluster_count = max(1, (total_sectors * bytes_per_sector -
                                 data_start) // cluster_size)

    def fat_value(cluster):
        offset = fat_start + cluster * 4
        return int.from_bytes(image[offset:offset + 4], "little") & 0x0FFFFFFF

    try:
        base_name, extension = filename.upper().split(".", 1)
        short_name = base_name.encode("ascii").ljust(8, b" ") + \
            extension.encode("ascii").ljust(3, b" ")
    except (UnicodeEncodeError, ValueError):
        return False

    cluster = root_cluster
    for _ in range(data_cluster_count):
        if cluster < 2 or cluster >= 0x0FFFFFF8:
            return False
        directory_offset = data_start + (cluster - 2) * cluster_size
        directory = image[directory_offset:directory_offset + cluster_size]
        for offset in range(0, len(directory), 32):
            entry = directory[offset:offset + 32]
            if len(entry) < 32:
                break
            if entry[0] == 0x00:
                return False
            if entry[0] == 0xE5 or entry[11] == 0x0F:
                continue
            if bytes(entry[:11]) == short_name:
                return True
        cluster = fat_value(cluster)
    return False


def create_empty_disk(directory):
    """FAT32 image with no files at all — used by the vt spawn-exhaustion
    scenario where /shell3.elf must be absent."""
    disk_path = Path(directory) / "disk.img"
    with disk_path.open("wb") as disk:
        disk.truncate(64 * 1024 * 1024)
    mkfs = shutil.which("mkfs.fat")
    if mkfs is None:
        raise IntegrationFailure("mkfs.fat is required for FAT32 QEMU integration")
    subprocess.run(
        [mkfs, "-F", "32", "-n", "MYOS", str(disk_path)],
        cwd=ROOT,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=True,
    )
    return disk_path


def create_test_disk(directory):
    disk_path = Path(directory) / "disk.img"
    with disk_path.open("wb") as disk:
        disk.truncate(64 * 1024 * 1024)

    mkfs = shutil.which("mkfs.fat")
    if mkfs is None:
        raise IntegrationFailure("mkfs.fat is required for FAT32 QEMU integration")
    subprocess.run(
        [mkfs, "-F", "32", "-n", "MYOS", str(disk_path)],
        cwd=ROOT,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=True,
    )
    grow_root_dir(disk_path, 4)

    nasm = shutil.which("nasm")
    if nasm is None:
        raise IntegrationFailure("NASM is required to assemble the FAT32 ELF demo")
    demo_path = Path(directory) / "demo.elf"
    subprocess.run(
        [nasm, "-f", "bin", str(ROOT / "boot" / "elf_demo.asm"),
         "-o", str(demo_path)],
        cwd=ROOT,
        check=True,
    )
    add_root_file(disk_path, "demo.elf", demo_path.read_bytes())

    fs_demo_path = Path(directory) / "fsdemo.elf"
    subprocess.run(
        [nasm, "-f", "bin", str(ROOT / "test" / "integration" / "fs_demo.asm"),
         "-o", str(fs_demo_path)],
        cwd=ROOT,
        check=True,
    )
    add_root_file(disk_path, "fsdemo.elf", fs_demo_path.read_bytes())

    sig_demo_path = Path(directory) / "sigdemo.elf"
    subprocess.run(
        [nasm, "-f", "bin", str(ROOT / "test" / "integration" / "sig_demo.asm"),
         "-o", str(sig_demo_path)],
        cwd=ROOT,
        check=True,
    )
    add_root_file(disk_path, "sigdemo.elf", sig_demo_path.read_bytes())

    forgesp_demo_path = Path(directory) / "forgesp.elf"
    subprocess.run(
        ["nasm", "-f", "bin",
         str(ROOT / "test" / "integration" / "forgesp_demo.asm"),
         "-o", str(forgesp_demo_path)],
        cwd=ROOT,
        check=True,
    )
    add_root_file(disk_path, "forgesp.elf", forgesp_demo_path.read_bytes())

    tramp_demo_path = Path(directory) / "tramp.elf"
    subprocess.run(
        ["nasm", "-f", "bin",
         str(ROOT / "test" / "integration" / "tramp_demo.asm"),
         "-o", str(tramp_demo_path)],
        cwd=ROOT,
        check=True,
    )
    add_root_file(disk_path, "tramp.elf", tramp_demo_path.read_bytes())

    for mode, filename in ((0, "stack.elf"), (1, "faultu.elf"),
                           (2, "faultp.elf"), (3, "oom.elf"),
                           (4, "heapu.elf")):
        fault_path = Path(directory) / filename
        subprocess.run(
            [nasm, "-f", "bin", f"-DFAULT_MODE={mode}",
             str(ROOT / "test" / "integration" / "fault_demo.asm"),
             "-o", str(fault_path)],
            cwd=ROOT,
            check=True,
        )
        add_root_file(disk_path, filename, fault_path.read_bytes())

    bufcheck_path = Path(directory) / "bufcheck.elf"
    subprocess.run(
        ["nasm", "-f", "bin",
         str(ROOT / "test" / "integration" / "bufcheck_demo.asm"),
         "-o", str(bufcheck_path)],
        cwd=ROOT,
        check=True,
    )
    add_root_file(disk_path, "bufcheck.elf", bufcheck_path.read_bytes())

    heap_path = Path(directory) / "heap.elf"
    subprocess.run(
        ["nasm", "-f", "bin",
         str(ROOT / "test" / "integration" / "heap_demo.asm"),
         "-o", str(heap_path)],
        cwd=ROOT,
        check=True,
    )
    add_root_file(disk_path, "heap.elf", heap_path.read_bytes())

    sleep_path = Path(directory) / "sleep.elf"
    subprocess.run(
        ["nasm", "-f", "bin",
         str(ROOT / "test" / "integration" / "sleep_demo.asm"),
         "-o", str(sleep_path)],
        cwd=ROOT,
        check=True,
    )
    add_root_file(disk_path, "sleep.elf", sleep_path.read_bytes())

    iowait_path = Path(directory) / "iowait.elf"
    subprocess.run(
        ["nasm", "-f", "bin",
         str(ROOT / "test" / "integration" / "iowait_demo.asm"),
         "-o", str(iowait_path)],
        cwd=ROOT,
        check=True,
    )
    add_root_file(disk_path, "iowait.elf", iowait_path.read_bytes())

    nx_path = Path(directory) / "nxdemo.elf"
    subprocess.run(
        ["nasm", "-f", "bin",
         str(ROOT / "test" / "integration" / "nx_demo.asm"),
         "-o", str(nx_path)],
        cwd=ROOT,
        check=True,
    )
    add_root_file(disk_path, "nxdemo.elf", nx_path.read_bytes())
    return disk_path


def create_shell3_test_disk(directory):
    """Test disk plus build/shell3.elf so both vts get real Ring 3
    shells — required for scenarios that switch terminals."""
    disk_path = create_test_disk(directory)
    shell3 = ROOT / "build" / "shell3.elf"
    if not shell3.is_file():
        raise IntegrationFailure(
            "build/shell3.elf is required; run `make shell3` first")
    add_file(disk_path, "boot/shell3.elf", shell3.read_bytes())
    return disk_path
