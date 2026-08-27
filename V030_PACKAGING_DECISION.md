# v0.3.0 Windows packaging decision

## Decision

Use **PyInstaller 6.22.2 in one-folder (`onedir`) mode** for the v0.3.0 Phase 1
Windows portable candidate.

The ZIP contains one self-contained application directory with
`Emby-1Password-Broker.exe`, PyInstaller's private runtime directory,
`QUICKSTART.txt`, and `LICENSE`. Users extract the ZIP and double-click the EXE;
they do not install Python or run `pip`.

## Comparison

| Criterion | PyInstaller | Nuitka | cx_Freeze |
|---|---|---|---|
| Tkinter | Built-in collection support and established Windows GUI mode | Supported, but standalone compilation adds plugin/compiler considerations | Supported through a GUI executable configuration |
| OpenAI SDK | Standard Python import collection; can be inspected in an onedir bundle | Standalone dependency analysis is capable but compilation makes diagnosis heavier | Standard module freezing, with more explicit build configuration likely |
| Windows x64 | Native Windows build produces a self-contained runtime | Native Windows standalone/onefile supported | Native Windows folder distribution supported |
| Build burden | Lowest for this pure-Python Tkinter codebase | Requires a C toolchain and substantially longer builds | Moderate; Windows runtime redistribution details add operational work |
| Startup and inspection | `onedir` avoids onefile extraction and exposes collected files for audit | Standalone is inspectable; onefile should follow standalone validation | Folder output is inspectable |
| False-positive surface | Unsigned frozen apps can still trigger reputation warnings; UPX is disabled | Native compilation may help some scanners but is not a guarantee | Unsigned frozen apps have the same reputation limitation |
| Maintenance | Small spec plus one PowerShell build script | More compiler- and plugin-specific maintenance | More packaging configuration for no clear Phase 1 benefit |

## Why onedir instead of onefile

PyInstaller's official documentation recommends validating a one-folder bundle
before attempting one-file mode. One-file mode extracts its embedded runtime to
a temporary directory on each launch and starts more slowly. Phase 1 already
ships a ZIP containing documentation and a license, so a self-contained folder
does not add a meaningful user step and is easier to inspect and troubleshoot.

The build disables UPX, uses a pinned PyInstaller version, keeps runtime state
outside the bundle, and is scripted from tracked inputs. This is a repeatable
build procedure, not a claim that independently produced ZIP bytes are
bit-for-bit reproducible across different Windows/Python/dependency environments.

## Rejected alternatives for Phase 1

- **Nuitka:** capable of standalone Windows output, but it introduces a C
  compiler/toolchain and a larger maintenance surface without a product need to
  compile the current architecture.
- **cx_Freeze:** capable of a Windows folder build, but offers no decisive
  advantage here and requires additional attention to Windows runtime
  redistribution and setup configuration.

No installer, MSI, code signing, UPX compression, bundled `op.exe`, updater, or
administrator requirement is introduced.

## Sources

- PyInstaller operating modes: https://pyinstaller.org/en/stable/operating-mode.html
- PyInstaller usage: https://pyinstaller.org/en/stable/usage.html
- Nuitka user manual: https://nuitka.net/user-documentation/user-manual.html
- cx_Freeze documentation: https://cx-freeze.readthedocs.io/en/stable/
