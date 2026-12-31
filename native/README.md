# Native syntax-check helpers

`LadDLL.dll` is a 32-bit native DLL. Build the helper with an x86 .NET
Framework compiler:

```powershell
.\native\build.ps1
```

The build creates:

- `LadSyntaxCheck.exe`: calls ordinal `#121` (`SyntaxCheck`) and reports the
  native error count/line/type.

Run the syntax helper directly for diagnostics:

```powershell
$LAD_DLL = 'C:\path\to\LadEditor\LadDLL.dll'
native\bin\LadSyntaxCheck.exe .\file.lad $LAD_DLL
```

The syntax helper uses Win32/StdCall on x86, matching MLCEdit's default
`DllImport` calling convention. It initializes the DLL private-key state with
the formula recovered from MLCEdit before invoking `SyntaxCheck`.
