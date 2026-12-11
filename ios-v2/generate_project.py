#!/usr/bin/env python3
"""Generate RbitNext.xcodeproj: the iPhone app plus its widget extension
(Live Activity, Dynamic Island and lock screen widgets).

Run from this directory after adding or removing files:  python3 generate_project.py
No dependencies. Swift files in Shared/ are compiled into both targets.
"""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PROJECT = ROOT / "RbitNext.xcodeproj"
APP = "RbitNext"
EXT = "RbitWidgets"
APP_BUNDLE = "dev.dreyze.rbit.next"
EXT_BUNDLE = APP_BUNDLE + ".widgets"
DEPLOYMENT = "17.0"
TOP_DIRS = ["App", "Shared", "Widgets"]

objects: dict[str, dict] = {}


def uid(label: str) -> str:
    return hashlib.md5(label.encode("utf-8")).hexdigest()[:24].upper()


def file_type(path: Path) -> str:
    return {
        ".swift": "sourcecode.swift",
        ".plist": "text.plist.xml",
        ".entitlements": "text.plist.entitlements",
        ".xcassets": "folder.assetcatalog",
    }.get(path.suffix, "text")


# ---- groups and file references -------------------------------------------------------------

file_refs: dict[str, str] = {}  # posix path relative to ROOT -> id


def add_group(directory: Path) -> str:
    rel = directory.relative_to(ROOT).as_posix()
    gid = uid(f"group:{rel}")
    children: list[str] = []
    for child in sorted(directory.iterdir(), key=lambda p: (p.is_dir() and p.suffix != ".xcassets", p.name)):
        if child.name.startswith("."):
            continue
        if child.is_dir() and child.suffix != ".xcassets":
            children.append(add_group(child))
        else:
            crel = child.relative_to(ROOT).as_posix()
            fid = uid(f"file:{crel}")
            file_refs[crel] = fid
            objects[fid] = {
                "isa": "PBXFileReference",
                "lastKnownFileType": file_type(child),
                "path": child.name,
                "sourceTree": "<group>",
            }
            children.append(fid)
    objects[gid] = {"isa": "PBXGroup", "children": children, "path": directory.name, "sourceTree": "<group>"}
    return gid


top_groups = [add_group(ROOT / name) for name in TOP_DIRS]

app_product = uid("product:app")
ext_product = uid("product:ext")
objects[app_product] = {
    "isa": "PBXFileReference", "explicitFileType": "wrapper.application", "includeInIndex": "0",
    "path": f"{APP}.app", "sourceTree": "BUILT_PRODUCTS_DIR",
}
objects[ext_product] = {
    "isa": "PBXFileReference", "explicitFileType": "wrapper.app-extension", "includeInIndex": "0",
    "path": f"{EXT}.appex", "sourceTree": "BUILT_PRODUCTS_DIR",
}
products_group = uid("group:Products")
objects[products_group] = {
    "isa": "PBXGroup", "children": [app_product, ext_product], "name": "Products", "sourceTree": "<group>",
}
main_group = uid("group:main")
objects[main_group] = {"isa": "PBXGroup", "children": top_groups + [products_group], "sourceTree": "<group>"}


# ---- build phases -----------------------------------------------------------------------------

def build_file(target: str, path: str, settings: dict | None = None) -> str:
    bid = uid(f"build:{target}:{path}")
    entry = {"isa": "PBXBuildFile", "fileRef": file_refs[path]}
    if settings:
        entry["settings"] = settings
    objects[bid] = entry
    return bid


def phase(target: str, isa: str, files: list[str], **extra) -> str:
    pid = uid(f"phase:{target}:{isa}:{extra.get('name', '')}")
    objects[pid] = {
        "isa": isa, "buildActionMask": "2147483647", "files": files,
        **extra, "runOnlyForDeploymentPostprocessing": "0",
    }
    return pid


def swift_in(*dirs: str) -> list[str]:
    return sorted(p for p in file_refs if p.endswith(".swift") and p.split("/")[0] in dirs)


ext_product_build = uid("build:embed:ext")
objects[ext_product_build] = {
    "isa": "PBXBuildFile", "fileRef": ext_product,
    "settings": {"ATTRIBUTES": ["RemoveHeadersOnCopy"]},
}

app_phases = [
    phase(APP, "PBXSourcesBuildPhase", [build_file(APP, p) for p in swift_in("App", "Shared")]),
    phase(APP, "PBXFrameworksBuildPhase", []),
    phase(APP, "PBXResourcesBuildPhase", [build_file(APP, "App/Assets.xcassets")]),
    phase(APP, "PBXCopyFilesBuildPhase", [ext_product_build], name="Embed Foundation Extensions",
          dstPath="", dstSubfolderSpec="13"),
]
ext_phases = [
    phase(EXT, "PBXSourcesBuildPhase", [build_file(EXT, p) for p in swift_in("Widgets", "Shared")]),
    phase(EXT, "PBXFrameworksBuildPhase", []),
    phase(EXT, "PBXResourcesBuildPhase", []),
]


# ---- build settings ---------------------------------------------------------------------------

common_project = {
    "ALWAYS_SEARCH_USER_PATHS": "NO",
    "ASSETCATALOG_COMPILER_GENERATE_SWIFT_ASSET_SYMBOL_EXTENSIONS": "YES",
    "CLANG_ENABLE_MODULES": "YES",
    "CLANG_ENABLE_OBJC_ARC": "YES",
    "COPY_PHASE_STRIP": "NO",
    "ENABLE_STRICT_OBJC_MSGSEND": "YES",
    "ENABLE_USER_SCRIPT_SANDBOXING": "YES",
    "GCC_C_LANGUAGE_STANDARD": "gnu17",
    "GCC_NO_COMMON_BLOCKS": "YES",
    "IPHONEOS_DEPLOYMENT_TARGET": DEPLOYMENT,
    "LOCALIZATION_PREFERS_STRING_CATALOGS": "YES",
    "MTL_FAST_MATH": "YES",
    "SDKROOT": "iphoneos",
    "SWIFT_STRICT_CONCURRENCY": "minimal",
}
project_debug = {
    **common_project,
    "DEBUG_INFORMATION_FORMAT": "dwarf",
    "ENABLE_TESTABILITY": "YES",
    "GCC_DYNAMIC_NO_PIC": "NO",
    "GCC_OPTIMIZATION_LEVEL": "0",
    "GCC_PREPROCESSOR_DEFINITIONS": ["DEBUG=1", "$(inherited)"],
    "MTL_ENABLE_DEBUG_INFO": "INCLUDE_SOURCE",
    "ONLY_ACTIVE_ARCH": "YES",
    "SWIFT_ACTIVE_COMPILATION_CONDITIONS": "DEBUG $(inherited)",
    "SWIFT_OPTIMIZATION_LEVEL": "-Onone",
}
project_release = {
    **common_project,
    "DEBUG_INFORMATION_FORMAT": "dwarf-with-dsym",
    "ENABLE_NS_ASSERTIONS": "NO",
    "MTL_ENABLE_DEBUG_INFO": "NO",
    "SWIFT_COMPILATION_MODE": "wholemodule",
    "SWIFT_OPTIMIZATION_LEVEL": "-O",
    "VALIDATE_PRODUCT": "YES",
}
common_target = {
    "CODE_SIGN_STYLE": "Automatic",
    "CURRENT_PROJECT_VERSION": "1",
    "DEVELOPMENT_TEAM": "",
    "GENERATE_INFOPLIST_FILE": "NO",
    "IPHONEOS_DEPLOYMENT_TARGET": DEPLOYMENT,
    "MARKETING_VERSION": "2.0",
    "PRODUCT_NAME": "$(TARGET_NAME)",
    "SUPPORTED_PLATFORMS": "iphoneos iphonesimulator",
    "SUPPORTS_MACCATALYST": "NO",
    "SUPPORTS_MAC_DESIGNED_FOR_IPHONE_IPAD": "NO",
    "SWIFT_EMIT_LOC_STRINGS": "YES",
    "SWIFT_STRICT_CONCURRENCY": "minimal",
    "SWIFT_VERSION": "5.0",
    "TARGETED_DEVICE_FAMILY": "1",
}
app_settings = {
    **common_target,
    "ASSETCATALOG_COMPILER_APPICON_NAME": "AppIcon",
    "ASSETCATALOG_COMPILER_GLOBAL_ACCENT_COLOR_NAME": "AccentColor",
    "CODE_SIGN_ENTITLEMENTS": "App/RbitNext.entitlements",
    "ENABLE_PREVIEWS": "YES",
    "INFOPLIST_FILE": "App/Info.plist",
    "LD_RUNPATH_SEARCH_PATHS": ["$(inherited)", "@executable_path/Frameworks"],
    "PRODUCT_BUNDLE_IDENTIFIER": APP_BUNDLE,
}
ext_settings = {
    **common_target,
    "CODE_SIGN_ENTITLEMENTS": "Widgets/RbitWidgets.entitlements",
    "INFOPLIST_FILE": "Widgets/Info.plist",
    "LD_RUNPATH_SEARCH_PATHS": ["$(inherited)", "@executable_path/Frameworks", "@executable_path/../../Frameworks"],
    "PRODUCT_BUNDLE_IDENTIFIER": EXT_BUNDLE,
    "SKIP_INSTALL": "YES",
}


def config_list(owner: str, debug: dict, release: dict) -> str:
    ids = []
    for name, settings in (("Debug", debug), ("Release", release)):
        cid = uid(f"config:{owner}:{name}")
        objects[cid] = {"isa": "XCBuildConfiguration", "buildSettings": settings, "name": name}
        ids.append(cid)
    lid = uid(f"configlist:{owner}")
    objects[lid] = {
        "isa": "XCConfigurationList", "buildConfigurations": ids,
        "defaultConfigurationIsVisible": "0", "defaultConfigurationName": "Release",
    }
    return lid


# ---- targets and project ----------------------------------------------------------------------

project_id = uid("project")
app_target = uid("target:app")
ext_target = uid("target:ext")

proxy = uid("proxy:ext")
objects[proxy] = {
    "isa": "PBXContainerItemProxy", "containerPortal": project_id, "proxyType": "1",
    "remoteGlobalIDString": ext_target, "remoteInfo": EXT,
}
dependency = uid("dependency:ext")
objects[dependency] = {"isa": "PBXTargetDependency", "target": ext_target, "targetProxy": proxy}

objects[app_target] = {
    "isa": "PBXNativeTarget",
    "buildConfigurationList": config_list("app", app_settings, app_settings),
    "buildPhases": app_phases, "buildRules": [], "dependencies": [dependency],
    "name": APP, "productName": APP, "productReference": app_product,
    "productType": "com.apple.product-type.application",
}
objects[ext_target] = {
    "isa": "PBXNativeTarget",
    "buildConfigurationList": config_list("ext", ext_settings, ext_settings),
    "buildPhases": ext_phases, "buildRules": [], "dependencies": [],
    "name": EXT, "productName": EXT, "productReference": ext_product,
    "productType": "com.apple.product-type.app-extension",
}
objects[project_id] = {
    "isa": "PBXProject",
    "attributes": {
        "BuildIndependentTargetsInParallel": "1",
        "LastSwiftUpdateCheck": "1600",
        "LastUpgradeCheck": "1600",
        "TargetAttributes": {
            app_target: {"CreatedOnToolsVersion": "16.0"},
            ext_target: {"CreatedOnToolsVersion": "16.0"},
        },
    },
    "buildConfigurationList": config_list("project", project_debug, project_release),
    "compatibilityVersion": "Xcode 14.0",
    "developmentRegion": "ru",
    "hasScannedForEncodings": "0",
    "knownRegions": ["en", "Base", "ru"],
    "mainGroup": main_group,
    "productRefGroup": products_group,
    "projectDirPath": "",
    "projectRoot": "",
    "targets": [app_target, ext_target],
}


# ---- serialisation ------------------------------------------------------------------------------

PLAIN = re.compile(r"^[A-Za-z0-9_./]+$")


def q(value: str) -> str:
    if PLAIN.match(value):
        return value
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def dump(value, indent: int) -> str:
    pad = "\t" * indent
    if isinstance(value, dict):
        body = "".join(f"{pad}\t{q(k)} = {dump(v, indent + 1)};\n" for k, v in value.items())
        return "{\n" + body + pad + "}"
    if isinstance(value, list):
        body = "".join(f"{pad}\t{dump(v, indent + 1)},\n" for v in value)
        return "(\n" + body + pad + ")"
    return q(str(value))


out = ["// !$*UTF8*$!\n{\n\tarchiveVersion = 1;\n\tclasses = {\n\t};\n\tobjectVersion = 56;\n\tobjects = {\n"]
for isa in sorted({o["isa"] for o in objects.values()}):
    out.append(f"\n/* Begin {isa} section */\n")
    for oid in sorted(k for k, o in objects.items() if o["isa"] == isa):
        out.append(f"\t\t{oid} = {dump(objects[oid], 2)};\n")
    out.append(f"/* End {isa} section */\n")
out.append(f"\t}};\n\trootObject = {project_id};\n}}\n")

PROJECT.mkdir(parents=True, exist_ok=True)
(PROJECT / "project.pbxproj").write_text("".join(out), encoding="utf-8", newline="\n")


# ---- shared scheme ------------------------------------------------------------------------------

def buildable(target: str, name: str, product: str) -> str:
    return (
        f'<BuildableReference BuildableIdentifier="primary" BlueprintIdentifier="{target}" '
        f'BuildableName="{product}" BlueprintName="{name}" ReferencedContainer="container:{PROJECT.name}"/>'
    )


app_ref = buildable(app_target, APP, f"{APP}.app")
ext_ref = buildable(ext_target, EXT, f"{EXT}.appex")
scheme = f'''<?xml version="1.0" encoding="UTF-8"?>
<Scheme LastUpgradeVersion="1600" version="1.7">
   <BuildAction parallelizeBuildables="YES" buildImplicitDependencies="YES">
      <BuildActionEntries>
         <BuildActionEntry buildForTesting="YES" buildForRunning="YES" buildForProfiling="YES" buildForArchiving="YES" buildForAnalyzing="YES">
            {app_ref}
         </BuildActionEntry>
         <BuildActionEntry buildForTesting="YES" buildForRunning="YES" buildForProfiling="YES" buildForArchiving="YES" buildForAnalyzing="YES">
            {ext_ref}
         </BuildActionEntry>
      </BuildActionEntries>
   </BuildAction>
   <TestAction buildConfiguration="Debug" selectedDebuggerIdentifier="Xcode.DebuggerFoundation.Debugger.LLDB" selectedLauncherIdentifier="Xcode.DebuggerFoundation.Launcher.LLDB" shouldUseLaunchSchemeArgsEnv="YES" shouldAutocreateTestPlan="YES">
   </TestAction>
   <LaunchAction buildConfiguration="Debug" selectedDebuggerIdentifier="Xcode.DebuggerFoundation.Debugger.LLDB" selectedLauncherIdentifier="Xcode.DebuggerFoundation.Launcher.LLDB" launchStyle="0" useCustomWorkingDirectory="NO" ignoresPersistentStateOnLaunch="NO" debugDocumentVersioning="YES" debugServiceExtension="internal" allowLocationSimulation="YES">
      <BuildableProductRunnable runnableDebuggingMode="0">
         {app_ref}
      </BuildableProductRunnable>
   </LaunchAction>
   <ProfileAction buildConfiguration="Release" shouldUseLaunchSchemeArgsEnv="YES" savedToolIdentifier="" useCustomWorkingDirectory="NO" debugDocumentVersioning="YES">
      <BuildableProductRunnable runnableDebuggingMode="0">
         {app_ref}
      </BuildableProductRunnable>
   </ProfileAction>
   <AnalyzeAction buildConfiguration="Debug"/>
   <ArchiveAction buildConfiguration="Release" revealArchiveInOrganizer="YES"/>
</Scheme>
'''
scheme_dir = PROJECT / "xcshareddata" / "xcschemes"
scheme_dir.mkdir(parents=True, exist_ok=True)
(scheme_dir / f"{APP}.xcscheme").write_text(scheme, encoding="utf-8", newline="\n")

swift_count = len([p for p in file_refs if p.endswith(".swift")])
print(f"generated {PROJECT.name}: {APP} + {EXT}, {swift_count} Swift files")
