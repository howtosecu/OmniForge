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

AX_MAC26_COMPAT = r"""
// OmniForge macOS 15 SDK compatibility for macOS 26 Accessibility constants.
#if !defined(__MAC_26_0) || __MAC_OS_X_VERSION_MAX_ALLOWED < __MAC_26_0
#ifndef kAXApplicationAlertSubrole
#define kAXApplicationAlertSubrole CFSTR("AXApplicationAlert")
#endif
#ifndef kAXApplicationAlertDialogSubrole
#define kAXApplicationAlertDialogSubrole CFSTR("AXApplicationAlertDialog")
#endif
#ifndef kAXApplicationDialogSubrole
#define kAXApplicationDialogSubrole CFSTR("AXApplicationDialog")
#endif
#ifndef kAXApplicationGroupSubrole
#define kAXApplicationGroupSubrole CFSTR("AXApplicationGroup")
#endif
#ifndef kAXApplicationLogSubrole
#define kAXApplicationLogSubrole CFSTR("AXApplicationLog")
#endif
#ifndef kAXApplicationMarqueeSubrole
#define kAXApplicationMarqueeSubrole CFSTR("AXApplicationMarquee")
#endif
#ifndef kAXApplicationStatusSubrole
#define kAXApplicationStatusSubrole CFSTR("AXApplicationStatus")
#endif
#ifndef kAXApplicationTimerSubrole
#define kAXApplicationTimerSubrole CFSTR("AXApplicationTimer")
#endif
#ifndef kAXCodeStyleGroupSubrole
#define kAXCodeStyleGroupSubrole CFSTR("AXCodeStyleGroup")
#endif
#ifndef kAXDefinitionSubrole
#define kAXDefinitionSubrole CFSTR("AXDefinition")
#endif
#ifndef kAXDeleteStyleGroupSubrole
#define kAXDeleteStyleGroupSubrole CFSTR("AXDeleteStyleGroup")
#endif
#ifndef kAXDocumentArticleSubrole
#define kAXDocumentArticleSubrole CFSTR("AXDocumentArticle")
#endif
#ifndef kAXDocumentMathSubrole
#define kAXDocumentMathSubrole CFSTR("AXDocumentMath")
#endif
#ifndef kAXDocumentNoteSubrole
#define kAXDocumentNoteSubrole CFSTR("AXDocumentNote")
#endif
#ifndef kAXEmptyGroupSubrole
#define kAXEmptyGroupSubrole CFSTR("AXEmptyGroup")
#endif
#ifndef kAXFieldsetSubrole
#define kAXFieldsetSubrole CFSTR("AXFieldset")
#endif
#ifndef kAXInsertStyleGroupSubrole
#define kAXInsertStyleGroupSubrole CFSTR("AXInsertStyleGroup")
#endif
#ifndef kAXLandmarkBannerSubrole
#define kAXLandmarkBannerSubrole CFSTR("AXLandmarkBanner")
#endif
#ifndef kAXLandmarkComplementarySubrole
#define kAXLandmarkComplementarySubrole CFSTR("AXLandmarkComplementary")
#endif
#ifndef kAXLandmarkContentInfoSubrole
#define kAXLandmarkContentInfoSubrole CFSTR("AXLandmarkContentInfo")
#endif
#ifndef kAXLandmarkMainSubrole
#define kAXLandmarkMainSubrole CFSTR("AXLandmarkMain")
#endif
#ifndef kAXLandmarkNavigationSubrole
#define kAXLandmarkNavigationSubrole CFSTR("AXLandmarkNavigation")
#endif
#ifndef kAXLandmarkRegionSubrole
#define kAXLandmarkRegionSubrole CFSTR("AXLandmarkRegion")
#endif
#ifndef kAXLandmarkSearchSubrole
#define kAXLandmarkSearchSubrole CFSTR("AXLandmarkSearch")
#endif
#ifndef kAXMeterSubrole
#define kAXMeterSubrole CFSTR("AXMeter")
#endif
#ifndef kAXSubscriptStyleGroupSubrole
#define kAXSubscriptStyleGroupSubrole CFSTR("AXSubscriptStyleGroup")
#endif
#ifndef kAXSuperscriptStyleGroupSubrole
#define kAXSuperscriptStyleGroupSubrole CFSTR("AXSuperscriptStyleGroup")
#endif
#ifndef kAXSwitchSubrole
#define kAXSwitchSubrole CFSTR("AXSwitch")
#endif
#ifndef kAXTabPanelSubrole
#define kAXTabPanelSubrole CFSTR("AXTabPanel")
#endif
#ifndef kAXTermSubrole
#define kAXTermSubrole CFSTR("AXTerm")
#endif
#ifndef kAXTimeGroupSubrole
#define kAXTimeGroupSubrole CFSTR("AXTimeGroup")
#endif
#ifndef kAXUserInterfaceTooltipSubrole
#define kAXUserInterfaceTooltipSubrole CFSTR("AXUserInterfaceTooltip")
#endif
#ifndef kAXWebApplicationSubrole
#define kAXWebApplicationSubrole CFSTR("AXWebApplication")
#endif
#ifndef kAXEndTextMarkerAttribute
#define kAXEndTextMarkerAttribute CFSTR("AXEndTextMarker")
#endif
#ifndef kAXStartTextMarkerAttribute
#define kAXStartTextMarkerAttribute CFSTR("AXStartTextMarker")
#endif
#ifndef kAXSelectedTextMarkerRangeAttribute
#define kAXSelectedTextMarkerRangeAttribute CFSTR("AXSelectedTextMarkerRange")
#endif
#ifndef kAXValueAutofillAvailableAttribute
#define kAXValueAutofillAvailableAttribute CFSTR("AXValueAutofillAvailable")
#endif
#ifndef kAXNextTextMarkerForTextMarkerParameterizedAttribute
#define kAXNextTextMarkerForTextMarkerParameterizedAttribute CFSTR("AXNextTextMarkerForTextMarker")
#endif
#ifndef kAXStringForTextMarkerRangeParameterizedAttribute
#define kAXStringForTextMarkerRangeParameterizedAttribute CFSTR("AXStringForTextMarkerRange")
#endif
#ifndef kAXTextMarkerRangeForUIElementParameterizedAttribute
#define kAXTextMarkerRangeForUIElementParameterizedAttribute CFSTR("AXTextMarkerRangeForUIElement")
#endif
#ifndef kAXUIElementForTextMarkerParameterizedAttribute
#define kAXUIElementForTextMarkerParameterizedAttribute CFSTR("AXUIElementForTextMarker")
#endif
#ifndef kAXExpandedChangedNotification
#define kAXExpandedChangedNotification CFSTR("AXExpandedChanged")
#endif
#ifndef kAXInvalidStatusChangedNotification
#define kAXInvalidStatusChangedNotification CFSTR("AXInvalidStatusChanged")
#endif
#ifndef kAXLiveRegionChangedNotification
#define kAXLiveRegionChangedNotification CFSTR("AXLiveRegionChanged")
#endif
#ifndef kAXLiveRegionCreatedNotification
#define kAXLiveRegionCreatedNotification CFSTR("AXLiveRegionCreated")
#endif
#ifndef kAXLoadCompleteNotification
#define kAXLoadCompleteNotification CFSTR("AXLoadComplete")
#endif
#ifndef NSAccessibilitySearchCurrentElementKey
#define NSAccessibilitySearchCurrentElementKey @"AXStartElement"
#endif
#ifndef NSAccessibilitySearchDirectionKey
#define NSAccessibilitySearchDirectionKey @"AXDirection"
#endif
#ifndef NSAccessibilitySearchDirectionNext
#define NSAccessibilitySearchDirectionNext @"AXDirectionNext"
#endif
#ifndef NSAccessibilitySearchDirectionPrevious
#define NSAccessibilitySearchDirectionPrevious @"AXDirectionPrevious"
#endif
#ifndef NSAccessibilitySearchIdentifiersKey
#define NSAccessibilitySearchIdentifiersKey @"AXSearchIdentifiers"
#endif
#ifndef NSAccessibilitySearchResultsLimitKey
#define NSAccessibilitySearchResultsLimitKey @"AXResultsLimit"
#endif
#ifndef NSAccessibilitySearchTextKey
#define NSAccessibilitySearchTextKey @"AXSearchText"
#endif
#ifndef NSAccessibilityChildrenInNavigationOrderAttribute
#define NSAccessibilityChildrenInNavigationOrderAttribute @"AXChildrenInNavigationOrder"
#endif
#ifndef kAXDOMIdentifierAttribute
#define kAXDOMIdentifierAttribute CFSTR("AXDOMIdentifier")
#endif
#ifndef kAXMathFractionSubrole
#define kAXMathFractionSubrole CFSTR("AXMathFraction")
#endif
#ifndef kAXMathIdentifierSubrole
#define kAXMathIdentifierSubrole CFSTR("AXMathIdentifier")
#endif
#ifndef kAXMathMultiscriptSubrole
#define kAXMathMultiscriptSubrole CFSTR("AXMathMultiscript")
#endif
#ifndef kAXMathRowSubrole
#define kAXMathRowSubrole CFSTR("AXMathRow")
#endif
#ifndef kAXMathNumberSubrole
#define kAXMathNumberSubrole CFSTR("AXMathNumber")
#endif
#ifndef kAXMathOperatorSubrole
#define kAXMathOperatorSubrole CFSTR("AXMathOperator")
#endif
#ifndef kAXMathUnderOverSubrole
#define kAXMathUnderOverSubrole CFSTR("AXMathUnderOver")
#endif
#ifndef kAXMathRootSubrole
#define kAXMathRootSubrole CFSTR("AXMathRoot")
#endif
#ifndef kAXMathSquareRootSubrole
#define kAXMathSquareRootSubrole CFSTR("AXMathSquareRoot")
#endif
#ifndef kAXMathSubscriptSuperscriptSubrole
#define kAXMathSubscriptSuperscriptSubrole CFSTR("AXMathSubscriptSuperscript")
#endif
#ifndef kAXMathTableSubrole
#define kAXMathTableSubrole CFSTR("AXMathTable")
#endif
#ifndef kAXMathTableCellSubrole
#define kAXMathTableCellSubrole CFSTR("AXMathTableCell")
#endif
#ifndef kAXMathTableRowSubrole
#define kAXMathTableRowSubrole CFSTR("AXMathTableRow")
#endif
#ifndef kAXMathTextSubrole
#define kAXMathTextSubrole CFSTR("AXMathText")
#endif
#ifndef kAXAttributedStringForTextMarkerRangeParameterizedAttribute
#define kAXAttributedStringForTextMarkerRangeParameterizedAttribute CFSTR("AXAttributedStringForTextMarkerRange")
#endif
#ifndef kAXBoundsForTextMarkerRangeParameterizedAttribute
#define kAXBoundsForTextMarkerRangeParameterizedAttribute CFSTR("AXBoundsForTextMarkerRange")
#endif
#ifndef kAXEditableAncestorAttribute
#define kAXEditableAncestorAttribute CFSTR("AXEditableAncestor")
#endif
#ifndef kAXElementBusyChangedNotification
#define kAXElementBusyChangedNotification CFSTR("AXElementBusyChanged")
#endif
#ifndef kAXErrorMessageElementsAttribute
#define kAXErrorMessageElementsAttribute CFSTR("AXErrorMessageElements")
#endif
#ifndef kAXHighestEditableAncestorAttribute
#define kAXHighestEditableAncestorAttribute CFSTR("AXHighestEditableAncestor")
#endif
#ifndef kAXHighlightStringAttribute
#define kAXHighlightStringAttribute CFSTR("AXHighlight")
#endif
#ifndef kAXIndexForTextMarkerParameterizedAttribute
#define kAXIndexForTextMarkerParameterizedAttribute CFSTR("AXIndexForTextMarker")
#endif
#ifndef kAXIsSuggestedDeletionStringAttribute
#define kAXIsSuggestedDeletionStringAttribute CFSTR("AXIsSuggestedDeletion")
#endif
#ifndef kAXIsSuggestedInsertionStringAttribute
#define kAXIsSuggestedInsertionStringAttribute CFSTR("AXIsSuggestedInsertion")
#endif
#ifndef kAXIsSuggestionStringAttribute
#define kAXIsSuggestionStringAttribute CFSTR("AXIsSuggestion")
#endif
#ifndef kAXLeftLineTextMarkerRangeForTextMarkerParameterizedAttribute
#define kAXLeftLineTextMarkerRangeForTextMarkerParameterizedAttribute CFSTR("AXLeftLineTextMarkerRangeForTextMarker")
#endif
#ifndef kAXLeftWordTextMarkerRangeForTextMarkerParameterizedAttribute
#define kAXLeftWordTextMarkerRangeForTextMarkerParameterizedAttribute CFSTR("AXLeftWordTextMarkerRangeForTextMarker")
#endif
#ifndef kAXLengthForTextMarkerRangeParameterizedAttribute
#define kAXLengthForTextMarkerRangeParameterizedAttribute CFSTR("AXLengthForTextMarkerRange")
#endif
#ifndef kAXLineForTextMarkerParameterizedAttribute
#define kAXLineForTextMarkerParameterizedAttribute CFSTR("AXLineForTextMarker")
#endif
#ifndef kAXLineTextMarkerRangeForTextMarkerParameterizedAttribute
#define kAXLineTextMarkerRangeForTextMarkerParameterizedAttribute CFSTR("AXLineTextMarkerRangeForTextMarker")
#endif
#ifndef kAXNextLineEndTextMarkerForTextMarkerParameterizedAttribute
#define kAXNextLineEndTextMarkerForTextMarkerParameterizedAttribute CFSTR("AXNextLineEndTextMarkerForTextMarker")
#endif
#ifndef kAXNextParagraphEndTextMarkerForTextMarkerParameterizedAttribute
#define kAXNextParagraphEndTextMarkerForTextMarkerParameterizedAttribute CFSTR("AXNextParagraphEndTextMarkerForTextMarker")
#endif
#ifndef kAXNextSentenceEndTextMarkerForTextMarkerParameterizedAttribute
#define kAXNextSentenceEndTextMarkerForTextMarkerParameterizedAttribute CFSTR("AXNextSentenceEndTextMarkerForTextMarker")
#endif
#ifndef kAXNextWordEndTextMarkerForTextMarkerParameterizedAttribute
#define kAXNextWordEndTextMarkerForTextMarkerParameterizedAttribute CFSTR("AXNextWordEndTextMarkerForTextMarker")
#endif
#ifndef kAXParagraphTextMarkerRangeForTextMarkerParameterizedAttribute
#define kAXParagraphTextMarkerRangeForTextMarkerParameterizedAttribute CFSTR("AXParagraphTextMarkerRangeForTextMarker")
#endif
#ifndef kAXPreviousLineStartTextMarkerForTextMarkerParameterizedAttribute
#define kAXPreviousLineStartTextMarkerForTextMarkerParameterizedAttribute CFSTR("AXPreviousLineStartTextMarkerForTextMarker")
#endif
#ifndef kAXPreviousParagraphStartTextMarkerForTextMarkerParameterizedAttribute
#define kAXPreviousParagraphStartTextMarkerForTextMarkerParameterizedAttribute CFSTR("AXPreviousParagraphStartTextMarkerForTextMarker")
#endif
#ifndef kAXPreviousSentenceStartTextMarkerForTextMarkerParameterizedAttribute
#define kAXPreviousSentenceStartTextMarkerForTextMarkerParameterizedAttribute CFSTR("AXPreviousSentenceStartTextMarkerForTextMarker")
#endif
#ifndef kAXPreviousTextMarkerForTextMarkerParameterizedAttribute
#define kAXPreviousTextMarkerForTextMarkerParameterizedAttribute CFSTR("AXPreviousTextMarkerForTextMarker")
#endif
#ifndef kAXPreviousWordStartTextMarkerForTextMarkerParameterizedAttribute
#define kAXPreviousWordStartTextMarkerForTextMarkerParameterizedAttribute CFSTR("AXPreviousWordStartTextMarkerForTextMarker")
#endif
#ifndef kAXRightLineTextMarkerRangeForTextMarkerParameterizedAttribute
#define kAXRightLineTextMarkerRangeForTextMarkerParameterizedAttribute CFSTR("AXRightLineTextMarkerRangeForTextMarker")
#endif
#ifndef kAXRightWordTextMarkerRangeForTextMarkerParameterizedAttribute
#define kAXRightWordTextMarkerRangeForTextMarkerParameterizedAttribute CFSTR("AXRightWordTextMarkerRangeForTextMarker")
#endif
#ifndef kAXSentenceTextMarkerRangeForTextMarkerParameterizedAttribute
#define kAXSentenceTextMarkerRangeForTextMarkerParameterizedAttribute CFSTR("AXSentenceTextMarkerRangeForTextMarker")
#endif
#ifndef kAXStyleTextMarkerRangeForTextMarkerParameterizedAttribute
#define kAXStyleTextMarkerRangeForTextMarkerParameterizedAttribute CFSTR("AXStyleTextMarkerRangeForTextMarker")
#endif
#ifndef kAXTextMarkerForIndexParameterizedAttribute
#define kAXTextMarkerForIndexParameterizedAttribute CFSTR("AXTextMarkerForIndex")
#endif
#ifndef kAXTextMarkerForPositionParameterizedAttribute
#define kAXTextMarkerForPositionParameterizedAttribute CFSTR("AXTextMarkerForPosition")
#endif
#ifndef kAXTextMarkerIsValidParameterizedAttribute
#define kAXTextMarkerIsValidParameterizedAttribute CFSTR("AXTextMarkerIsValid")
#endif
#ifndef kAXTextMarkerRangeForLineParameterizedAttribute
#define kAXTextMarkerRangeForLineParameterizedAttribute CFSTR("AXTextMarkerRangeForLine")
#endif
#ifndef kAXTextMarkerRangeForUnorderedTextMarkersParameterizedAttribute
#define kAXTextMarkerRangeForUnorderedTextMarkersParameterizedAttribute CFSTR("AXTextMarkerRangeForUnorderedTextMarkers")
#endif
#endif  // !defined(__MAC_26_0) || __MAC_OS_X_VERSION_MAX_ALLOWED < __MAC_26_0
"""

AX_PRIVATE_ATTRIBUTES_COMPAT = r"""
// OmniForge macOS 15 SDK compatibility for macOS 26 Accessibility attributes.
#if !defined(__MAC_26_0) || __MAC_OS_X_VERSION_MAX_ALLOWED < __MAC_26_0
#ifndef kAXARIAAtomicAttribute
#define kAXARIAAtomicAttribute CFSTR("AXARIAAtomic")
#endif
#ifndef kAXARIAColumnCountAttribute
#define kAXARIAColumnCountAttribute CFSTR("AXARIAColumnCount")
#endif
#ifndef kAXARIAColumnIndexAttribute
#define kAXARIAColumnIndexAttribute CFSTR("AXARIAColumnIndex")
#endif
#ifndef kAXARIACurrentAttribute
#define kAXARIACurrentAttribute CFSTR("AXARIACurrent")
#endif
#ifndef kAXARIALiveAttribute
#define kAXARIALiveAttribute CFSTR("AXARIALive")
#endif
#ifndef kAXARIAPosInSetAttribute
#define kAXARIAPosInSetAttribute CFSTR("AXARIAPosInSet")
#endif
#ifndef kAXARIARelevantAttribute
#define kAXARIARelevantAttribute CFSTR("AXARIARelevant")
#endif
#ifndef kAXARIARowCountAttribute
#define kAXARIARowCountAttribute CFSTR("AXARIARowCount")
#endif
#ifndef kAXARIARowIndexAttribute
#define kAXARIARowIndexAttribute CFSTR("AXARIARowIndex")
#endif
#ifndef kAXARIASetSizeAttribute
#define kAXARIASetSizeAttribute CFSTR("AXARIASetSize")
#endif
#ifndef kAXAccessKeyAttribute
#define kAXAccessKeyAttribute CFSTR("AXAccessKey")
#endif
#ifndef kAXBrailleLabelAttribute
#define kAXBrailleLabelAttribute CFSTR("AXBrailleLabel")
#endif
#ifndef kAXBrailleRoleDescriptionAttribute
#define kAXBrailleRoleDescriptionAttribute CFSTR("AXBrailleRoleDescription")
#endif
#ifndef kAXDOMClassListAttribute
#define kAXDOMClassListAttribute CFSTR("AXDOMClassList")
#endif
#ifndef kAXDOMIdentifierAttribute
#define kAXDOMIdentifierAttribute CFSTR("AXDOMIdentifier")
#endif
#ifndef kAXDropEffectsAttribute
#define kAXDropEffectsAttribute CFSTR("AXDropEffects")
#endif
#ifndef kAXElementBusyAttribute
#define kAXElementBusyAttribute CFSTR("AXElementBusy")
#endif
#ifndef kAXFocusableAncestorAttribute
#define kAXFocusableAncestorAttribute CFSTR("AXFocusableAncestor")
#endif
#ifndef kAXGrabbedAttribute
#define kAXGrabbedAttribute CFSTR("AXGrabbed")
#endif
#ifndef kAXHasPopupAttribute
#define kAXHasPopupAttribute CFSTR("AXHasPopup")
#endif
#ifndef kAXInvalidAttribute
#define kAXInvalidAttribute CFSTR("AXInvalid")
#endif
#ifndef kAXKeyShortcutsAttribute
#define kAXKeyShortcutsAttribute CFSTR("AXKeyShortcuts")
#endif
#ifndef kAXLoadedAttribute
#define kAXLoadedAttribute CFSTR("AXLoaded")
#endif
#ifndef kAXLoadingProgressAttribute
#define kAXLoadingProgressAttribute CFSTR("AXLoadingProgress")
#endif
#ifndef kAXMathBaseAttribute
#define kAXMathBaseAttribute CFSTR("AXMathBase")
#endif
#ifndef kAXMathFractionDenominatorAttribute
#define kAXMathFractionDenominatorAttribute CFSTR("AXMathFractionDenominator")
#endif
#ifndef kAXMathFractionNumeratorAttribute
#define kAXMathFractionNumeratorAttribute CFSTR("AXMathFractionNumerator")
#endif
#ifndef kAXMathOverAttribute
#define kAXMathOverAttribute CFSTR("AXMathOver")
#endif
#ifndef kAXMathPostscriptsAttribute
#define kAXMathPostscriptsAttribute CFSTR("AXMathPostscripts")
#endif
#ifndef kAXMathPrescriptsAttribute
#define kAXMathPrescriptsAttribute CFSTR("AXMathPrescripts")
#endif
#ifndef kAXMathRootIndexAttribute
#define kAXMathRootIndexAttribute CFSTR("AXMathRootIndex")
#endif
#ifndef kAXMathRootRadicandAttribute
#define kAXMathRootRadicandAttribute CFSTR("AXMathRootRadicand")
#endif
#ifndef kAXMathSubscriptAttribute
#define kAXMathSubscriptAttribute CFSTR("AXMathSubscript")
#endif
#ifndef kAXMathSuperscriptAttribute
#define kAXMathSuperscriptAttribute CFSTR("AXMathSuperscript")
#endif
#ifndef kAXMathUnderAttribute
#define kAXMathUnderAttribute CFSTR("AXMathUnder")
#endif
#ifndef kAXOwnsAttribute
#define kAXOwnsAttribute CFSTR("AXOwns")
#endif
#ifndef kAXPopupValueAttribute
#define kAXPopupValueAttribute CFSTR("AXPopupValue")
#endif
#endif  // !defined(__MAC_26_0) || __MAC_OS_X_VERSION_MAX_ALLOWED < __MAC_26_0
"""

def patch_ax_private_constants(root: str) -> int:
    count = 0
    for base_root in [root, os.path.join(root, "engine-src")]:
        hdr = os.path.join(base_root, "ui", "accessibility", "platform", "ax_private_webkit_constants_mac.h")
        if not os.path.exists(hdr):
            continue
        with open(hdr, "r", encoding="utf-8", errors="ignore") as f:
            c = f.read()
        if "OmniForge macOS 15 SDK compatibility for macOS 26 Accessibility constants" in c:
            continue
        sentinel = "#endif  // UI_ACCESSIBILITY_PLATFORM_AX_PRIVATE_WEBKIT_CONSTANTS_MAC_H_"
        if sentinel in c:
            c = c.replace(sentinel, AX_MAC26_COMPAT + "\n" + sentinel, 1)
        else:
            c = c + "\n" + AX_MAC26_COMPAT + "\n"
        with open(hdr, "w", encoding="utf-8", newline="\n") as f:
            f.write(c)
        print(f"[+] Added macOS 26 AX constant fallbacks in {hdr}.")
        count += 1

    for base_root in [root, os.path.join(root, "engine-src")]:
        attr_hdr = os.path.join(base_root, "ui", "accessibility", "platform", "ax_private_attributes_mac.h")
        if not os.path.exists(attr_hdr):
            continue
        with open(attr_hdr, "r", encoding="utf-8", errors="ignore") as f:
            c = f.read()
        if "OmniForge macOS 15 SDK compatibility for macOS 26 Accessibility attributes" in c:
            continue
        sentinel = "#endif  // UI_ACCESSIBILITY_PLATFORM_AX_PRIVATE_ATTRIBUTES_MAC_H_"
        if sentinel in c:
            c = c.replace(sentinel, AX_PRIVATE_ATTRIBUTES_COMPAT + "\n" + sentinel, 1)
        else:
            c = c + "\n" + AX_PRIVATE_ATTRIBUTES_COMPAT + "\n"
        with open(attr_hdr, "w", encoding="utf-8", newline="\n") as f:
            f.write(c)
        print(f"[+] Added macOS 26 AX attribute fallbacks in {attr_hdr}.")
        count += 1
    return count

def patch_remote_cocoa_glass_effect(root: str) -> int:
    count = 0
    for base_root in [root, os.path.join(root, "engine-src")]:
        bridge_path = os.path.join(
            base_root, "components", "remote_cocoa", "app_shim", "native_widget_ns_window_bridge.mm"
        )
        if not os.path.exists(bridge_path):
            continue
        with open(bridge_path, "r", encoding="utf-8", errors="ignore") as f:
            c = f.read()
        old_line = "    if ([view isKindOfClass:[NSGlassEffectView class]]) {"
        new_lines = (
            '    Class glass_effect_view_class = NSClassFromString(@"NSGlassEffectView");\n'
            "    if (glass_effect_view_class && [view isKindOfClass:glass_effect_view_class]) {"
        )
        if old_line in c:
            c = c.replace(old_line, new_lines, 1)
            with open(bridge_path, "w", encoding="utf-8", newline="\n") as f:
                f.write(c)
            print(f"[+] Guarded NSGlassEffectView with NSClassFromString in {bridge_path}.")
            count += 1
    return count

def patch_fido_icloud_keychain(root: str) -> int:
    count = 0
    for base_root in [root, os.path.join(root, "engine-src")]:
        kc_path = os.path.join(
            base_root, "device", "fido", "mac", "icloud_keychain_sys.mm"
        )
        if not os.path.exists(kc_path):
            continue
        with open(kc_path, "r", encoding="utf-8", errors="ignore") as f:
            c = f.read()
        old_block = (
            "    return [ASAuthorizationWebBrowserPublicKeyCredentialManager\n"
            "        isDeviceConfiguredForPasskeys];"
        )
        new_block = (
            "#if defined(__MAC_26_2) && __MAC_OS_X_VERSION_MAX_ALLOWED >= __MAC_26_2\n"
            + old_block
            + "\n#else\n"
            "    return false;\n"
            "#endif"
        )
        if old_block in c and "defined(__MAC_26_2)" not in c:
            c = c.replace(old_block, new_block, 1)
            with open(kc_path, "w", encoding="utf-8", newline="\n") as f:
                f.write(c)
            print(f"[+] Guarded isDeviceConfiguredForPasskeys in {kc_path}.")
            count += 1
    return count

def patch_browser_native_widget_mac(root: str) -> int:
    count = 0
    guard_open = "#if defined(__MAC_26_0) && __MAC_OS_X_VERSION_MAX_ALLOWED >= __MAC_26_0\n"
    guard_close = "\n#endif"
    old_glass_class = (
        "API_AVAILABLE(macos(26.0))\n"
        "@interface GlassFrameBackgroundView : NSGlassEffectView\n"
        "@end\n\n"
        "@implementation GlassFrameBackgroundView\n"
        "- (NSView*)hitTest:(NSPoint)point {\n"
        "  return nil;\n"
        "}\n"
        "@end"
    )
    old_glass_usage = (
        "  if (@available(macOS 26.0, *)) {\n"
        "    GetNSWindowHost()->SetLayerAndCompositorOpaque(false);\n"
        "    [ns_window setOpaque:NO];\n\n"
        "    // A completely transparent background ([NSColor clearColor]) causes AppKit\n"
        "    // to continuously invalidate the window surface, resulting in high CPU\n"
        "    // and energy usage. Using an almost-transparent color (alpha 0.001) avoids\n"
        "    // this performance issue while remaining visually indistinguishable.\n"
        "    [ns_window setBackgroundColor:[[NSColor windowBackgroundColor]\n"
        "                                      colorWithAlphaComponent:0.001]];\n\n"
        "    if (!glass_background_view_) {\n"
        "      NSView* const content_view = [ns_window contentView];\n\n"
        "      NSGlassEffectView* const glass_view =\n"
        "          [[GlassFrameBackgroundView alloc] initWithFrame:content_view.bounds];\n"
        "      glass_view.wantsLayer = YES;\n"
        "      glass_view.autoresizingMask = NSViewWidthSizable | NSViewHeightSizable;\n"
        "      glass_view.style = NSGlassEffectViewStyleRegular;\n\n"
        "      glass_view.tintColor = [NSColor clearColor];\n\n"
        "      NSView* tint_view = [[NSView alloc] initWithFrame:glass_view.bounds];\n"
        "      tint_view.wantsLayer = YES;\n"
        "      tint_view.autoresizingMask = NSViewWidthSizable | NSViewHeightSizable;\n\n"
        "      tint_view_ = tint_view;\n"
        "      [glass_view addSubview:tint_view_];\n\n"
        "      glass_background_view_ = glass_view;\n"
        "      [content_view addSubview:glass_background_view_\n"
        "                    positioned:NSWindowBelow\n"
        "                    relativeTo:nil];\n\n"
        "      NSView* opaque_view =\n"
        "          [[OpaqueFrameBackgroundView alloc] initWithFrame:content_view.bounds];\n"
        "      opaque_view.identifier =\n"
        "          remote_cocoa::kOpaqueFrameBackgroundViewIdentifier;\n"
        "      opaque_view.wantsLayer = YES;\n"
        "      opaque_view.layer.opaque = YES;\n"
        "      opaque_background_view_ = opaque_view;\n"
        "      [content_view addSubview:opaque_background_view_\n"
        "                    positioned:NSWindowBelow\n"
        "                    relativeTo:glass_background_view_];\n"
        "    }\n\n"
        "    UpdateBackgroundGeometry();\n"
        "    UpdateBackgroundColor();\n"
        "  }"
    )
    for base_root in [root, os.path.join(root, "engine-src")]:
        bnw_path = os.path.join(
            base_root, "chrome", "browser", "ui", "views", "frame", "browser_native_widget_mac.mm"
        )
        if not os.path.exists(bnw_path):
            continue
        with open(bnw_path, "r", encoding="utf-8", errors="ignore") as f:
            c = f.read()
        modified = False
        if old_glass_class in c and (guard_open + "API_AVAILABLE(macos(26.0))") not in c:
            c = c.replace(old_glass_class, guard_open + old_glass_class + guard_close, 1)
            modified = True
        if old_glass_usage in c and (guard_open + "  if (@available(macOS 26.0, *))") not in c:
            c = c.replace(old_glass_usage, guard_open + old_glass_usage + guard_close, 1)
            modified = True
        if modified:
            with open(bnw_path, "w", encoding="utf-8", newline="\n") as f:
                f.write(c)
            print(f"[+] Guarded NSGlassEffectView/GlassFrameBackgroundView in {bnw_path}.")
            count += 1
    return count

def patch_cdp_actor_session_tracker(root: str) -> int:
    count = 0
    old_guard = "#if BUILDFLAG(ENTERPRISE_CDP_ATTRIBUTION)"
    new_guard = (
        "#if BUILDFLAG(ENTERPRISE_CDP_ATTRIBUTION) && "
        "BUILDFLAG(ENTERPRISE_CLOUD_CONTENT_ANALYSIS)"
    )
    rel_paths = [
        os.path.join("chrome", "browser", "devtools", "chrome_devtools_manager_delegate.h"),
        os.path.join("chrome", "browser", "devtools", "chrome_devtools_manager_delegate.cc"),
    ]
    for base_root in [root, os.path.join(root, "engine-src")]:
        for rel_path in rel_paths:
            target_path = os.path.join(base_root, rel_path)
            if not os.path.exists(target_path):
                continue
            with open(target_path, "r", encoding="utf-8", errors="ignore") as f:
                c = f.read()
            if old_guard in c and new_guard not in c:
                c = c.replace(old_guard, new_guard)
                with open(target_path, "w", encoding="utf-8", newline="\n") as f:
                    f.write(c)
                print(f"[+] Guarded ENTERPRISE_CDP_ATTRIBUTION in {target_path}.")
                count += 1
    return count

def main():
    root = sys.argv[1] if len(sys.argv) > 1 else "."
    kcg_patched = patch_kcg_byte_order(root)
    display_patched = patch_display(root)
    proc_patched = patch_base_process_mac(root)
    ca_patched = patch_ca_renderer_layer_tree(root)
    ax_patched = patch_ax_private_constants(root)
    glass_patched = patch_remote_cocoa_glass_effect(root)
    fido_patched = patch_fido_icloud_keychain(root)
    bnw_patched = patch_browser_native_widget_mac(root)
    cdp_patched = patch_cdp_actor_session_tracker(root)
    print(f"[✔] macOS 15 SDK compatibility patch complete (kCGImageByteOrder32Host: {kcg_patched}, Display: {display_patched}, base/process: {proc_patched}, ca_renderer_layer_tree: {ca_patched}, ax_constants: {ax_patched}, remote_cocoa_glass: {glass_patched}, fido_icloud_keychain: {fido_patched}, browser_native_widget_mac: {bnw_patched}, cdp_actor_session_tracker: {cdp_patched}).")

if __name__ == "__main__":
    main()
