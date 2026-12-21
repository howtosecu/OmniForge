#!/usr/bin/env python3
"""
Patch missing CoreGraphics/AppKit constants and properties
for macOS 15 SDK compatibility in Chromium (Skia, Blink, ui/display/mac).
"""
import os
import sys
import glob

FALLBACK_CODE = """#ifndef kCGImageByteOrder32Host
#if defined(__BIG_ENDIAN__) && __BIG_ENDIAN__
#define kCGImageByteOrder32Host kCGImageByteOrder32Big
#else
#define kCGImageByteOrder32Host kCGImageByteOrder32Little
#endif
#endif
"""

NSSCREEN_CATEGORY = """
#if defined(__OBJC__)
#import <AppKit/AppKit.h>
@interface NSScreen (OmniForgeDisplayID)
@property(readonly) CGDirectDisplayID CGDirectDisplayID;
@end
@implementation NSScreen (OmniForgeDisplayID)
- (CGDirectDisplayID)CGDirectDisplayID {
  NSNumber* num = [[self deviceDescription] objectForKey:@"NSScreenNumber"];
  return num ? (CGDirectDisplayID)[num unsignedIntValue] : 0;
}
@end
#endif
"""

REPLACEMENT_TARGET = '(((NSNumber*)[[screen deviceDescription] objectForKey:@"NSScreenNumber"]).unsignedIntValue)'

def patch_kcg_byte_order(root: str) -> int:
    candidate_subdirs = [
        "skia",
        os.path.join("third_party", "blink"),
        "ui",
        "content",
        "base",
        "media",
        "chrome",
        "components",
    ]
    count = 0
    valid_exts = ('.mm', '.m', '.cc', '.cpp', '.h')

    for sub in candidate_subdirs:
        for search_base in [os.path.join(root, sub), os.path.join(root, "engine-src", sub)]:
            if not os.path.exists(search_base):
                continue
            for dirpath, _, filenames in os.walk(search_base):
                for f in filenames:
                    if f.endswith(valid_exts):
                        p = os.path.join(dirpath, f)
                        try:
                            with open(p, "r", encoding="utf-8", errors="ignore") as fp:
                                content = fp.read()
                            if "kCGImageByteOrder32Host" in content and "#define kCGImageByteOrder32Host" not in content:
                                with open(p, "w", encoding="utf-8") as fp:
                                    fp.write(FALLBACK_CODE + content)
                                print(f"[+] Successfully patched {p} with kCGImageByteOrder32Host fallback.")
                                count += 1
                        except Exception as e:
                            print(f"[!] Warning reading/writing {p}: {e}")
    return count

def patch_display(root: str) -> int:
    display_dirs = [
        os.path.join(root, "ui", "display", "mac"),
        os.path.join(root, "engine-src", "ui", "display", "mac"),
    ]

    count = 0
    for display_mac in display_dirs:
        if not os.path.exists(display_mac):
            continue
        # Restrict strictly to Objective-C++ implementation files (.mm)
        # NEVER append category implementation to header files (.h)
        files_to_check = glob.glob(os.path.join(display_mac, "*.mm"))
        for p in files_to_check:
            if os.path.exists(p):
                with open(p, "r", encoding="utf-8", errors="ignore") as f:
                    content = f.read()
                modified = False
                if "screen.CGDirectDisplayID" in content:
                    content = content.replace("screen.CGDirectDisplayID", REPLACEMENT_TARGET)
                    modified = True
                if "[screen CGDirectDisplayID]" in content:
                    content = content.replace("[screen CGDirectDisplayID]", REPLACEMENT_TARGET)
                    modified = True
                if "CGDirectDisplayID" in content and "OmniForgeDisplayID" not in content:
                    content = content + "\n" + NSSCREEN_CATEGORY
                    modified = True
                if modified:
                    with open(p, "w", encoding="utf-8") as f:
                        f.write(content)
                    print(f"[+] Successfully patched {p} with NSScreen CGDirectDisplayID compatibility.")
                    count += 1
    return count

def patch_base_process_mac(root: str) -> int:
    count = 0
    for base_root in [root, os.path.join(root, "engine-src")]:
        pm_path = os.path.join(base_root, "base", "process", "process_metrics_apple.mm")
        if os.path.exists(pm_path):
            with open(pm_path, "r", encoding="utf-8", errors="ignore") as f:
                c = f.read()
            old_block = (
                "  if (count >= HOST_VM_INFO64_REV2_COUNT) {\n"
                "    meminfo->compressor_swapped = ByteSize(PAGE_SIZE * vm_info.swapped_count);\n"
                "  }"
            )
            new_block = (
                "#if defined(HOST_VM_INFO64_REV2_COUNT)\n"
                "  if (count >= HOST_VM_INFO64_REV2_COUNT) {\n"
                "    meminfo->compressor_swapped = ByteSize(PAGE_SIZE * vm_info.swapped_count);\n"
                "  }\n"
                "#endif"
            )
            if old_block in c and "#if defined(HOST_VM_INFO64_REV2_COUNT)" not in c:
                c = c.replace(old_block, new_block, 1)
                with open(pm_path, "w", encoding="utf-8", newline="\n") as f:
                    f.write(c)
                print(f"[+] Guarded HOST_VM_INFO64_REV2_COUNT/swapped_count in {pm_path}.")
                count += 1

        lm_path = os.path.join(base_root, "base", "process", "launch_mac.cc")
        if os.path.exists(lm_path):
            with open(lm_path, "r", encoding="utf-8", errors="ignore") as f:
                c = f.read()
            old_chdir = (
                "    if (__builtin_available(macOS 26, *)) {\n"
                "      DPSXCHECK(posix_spawn_file_actions_addchdir(&file_actions_, path));\n"
                "    } else {\n"
                "      DPSXCHECK(posix_spawn_file_actions_addchdir_np(&file_actions_, path));\n"
                "    }"
            )
            new_chdir = (
                "#if defined(__MAC_26_0) && __MAC_OS_X_VERSION_MAX_ALLOWED >= __MAC_26_0\n"
                "    if (__builtin_available(macOS 26, *)) {\n"
                "      DPSXCHECK(posix_spawn_file_actions_addchdir(&file_actions_, path));\n"
                "    } else {\n"
                "      DPSXCHECK(posix_spawn_file_actions_addchdir_np(&file_actions_, path));\n"
                "    }\n"
                "#else\n"
                "    DPSXCHECK(posix_spawn_file_actions_addchdir_np(&file_actions_, path));\n"
                "#endif"
            )
            if old_chdir in c and "#if defined(__MAC_26_0)" not in c:
                c = c.replace(old_chdir, new_chdir, 1)
                with open(lm_path, "w", encoding="utf-8", newline="\n") as f:
                    f.write(c)
                print(f"[+] Guarded posix_spawn_file_actions_addchdir in {lm_path}.")
                count += 1
    return count

def patch_ca_renderer_layer_tree(root: str) -> int:
    count = 0
    for base_root in [root, os.path.join(root, "engine-src")]:
        ca_path = os.path.join(base_root, "ui", "accelerated_widget_mac", "ca_renderer_layer_tree.mm")
        if not os.path.exists(ca_path):
            continue
        with open(ca_path, "r", encoding="utf-8", errors="ignore") as f:
            c = f.read()
        old_block = (
            "      if (@available(macOS 26, iOS 26, *)) {\n"
            "        float max_hdr_headroom = gfx::ToneMapUtil::GetMaxHdrHeadroom(\n"
            "            io_surface_color_space_, hdr_metadata_);\n"
            "        if (io_surface_color_space_.IsHDR() || max_hdr_headroom > 0.f) {\n"
            "          // Assume that all HDR content uses the full 4 stops (16x linear)\n"
            "          // headroom that an XDR display supports. Replace this when an\n"
            "          // accurate\n"
            "          // TODO(https://crbug.com/540031280): Accurately track content HDR\n"
            "          // headroom.\n"
            "          ca_layer_.contentsHeadroom = 16.f;\n"
            "          ca_layer_.preferredDynamicRange = CADynamicRangeHigh;\n"
            "        } else {\n"
            "          ca_layer_.contentsHeadroom = 0.f;\n"
            "          ca_layer_.preferredDynamicRange = CADynamicRangeStandard;\n"
            "        }\n"
            "      }"
        )
        new_block = (
            "#if defined(__MAC_26_0) && __MAC_OS_X_VERSION_MAX_ALLOWED >= __MAC_26_0\n"
            + old_block + "\n"
            "#endif"
        )
        if old_block in c and "#if defined(__MAC_26_0)" not in c:
            c = c.replace(old_block, new_block, 1)
            with open(ca_path, "w", encoding="utf-8", newline="\n") as f:
                f.write(c)
            print(f"[+] Guarded CADynamicRange/contentsHeadroom in {ca_path}.")
            count += 1
        elif "contentsHeadroom" in c and "#if defined(__MAC_26_0)" not in c:
            # Fallback if upstream comment formatting changes
            import re
            pattern = re.compile(
                r"(      if \(@available\(macOS 26, iOS 26, \*\)\) \{.*?CADynamicRangeStandard;\s*\}\s*\})",
                re.DOTALL,
            )
            new_c, n = pattern.subn(
                r"#if defined(__MAC_26_0) && __MAC_OS_X_VERSION_MAX_ALLOWED >= __MAC_26_0\n\1\n#endif",
                c,
                count=1,
            )
            if n:
                with open(ca_path, "w", encoding="utf-8", newline="\n") as f:
                    f.write(new_c)
                print(f"[+] Guarded CADynamicRange/contentsHeadroom (regex) in {ca_path}.")
                count += 1
    return count

def main():
    root = sys.argv[1] if len(sys.argv) > 1 else "."
    kcg_patched = patch_kcg_byte_order(root)
    display_patched = patch_display(root)
    proc_patched = patch_base_process_mac(root)
    ca_patched = patch_ca_renderer_layer_tree(root)
    print(f"[✔] macOS 15 SDK compatibility patch complete (kCGImageByteOrder32Host: {kcg_patched}, Display: {display_patched}, base/process: {proc_patched}, ca_renderer_layer_tree: {ca_patched}).")

if __name__ == "__main__":
    main()
