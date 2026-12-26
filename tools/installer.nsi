; Installationsguiden för Windows. Byggs med tools/build_installer.py.
; Allt som behövs följer med, även Python. Guiden behöver varken internet, Git eller administratörsrätt.
Unicode true
!include MUI2.nsh
!include LogicLib.nsh
!include x64.nsh

!define NAME "Accountant App"
!define UNINST "Software\Microsoft\Windows\CurrentVersion\Uninstall\AccountantApp"

Name "${NAME}"
OutFile "${OUT}"
RequestExecutionLevel user
InstallDir "$LOCALAPPDATA\Programs\${NAME}"
SetCompressor /SOLID lzma
SetCompressorDictSize 64
BrandingText "${NAME} ${VERSION}"
VIProductVersion "${VERSION}.0"
VIAddVersionKey ProductName "${NAME}"
VIAddVersionKey FileDescription "${NAME} Setup"
VIAddVersionKey FileVersion "${VERSION}"
VIAddVersionKey LegalCopyright ""

!define MUI_ABORTWARNING
!define MUI_FINISHPAGE_RUN "$INSTDIR\python\pythonw.exe"
!define MUI_FINISHPAGE_RUN_PARAMETERS "-E -s -m accountant"
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
; Windows språk väljs automatiskt. Engelska används om inget av språken passar.
!insertmacro MUI_LANGUAGE "English"
!insertmacro MUI_LANGUAGE "Swedish"
!insertmacro MUI_LANGUAGE "Thai"

LangString running ${LANG_ENGLISH} "${NAME} is open. Close it and try again."
LangString running ${LANG_SWEDISH} "${NAME} är öppet. Stäng programmet och försök igen."
LangString running ${LANG_THAI} "${NAME} เปิดอยู่ กรุณาปิดโปรแกรมแล้วลองอีกครั้ง"
LangString only64 ${LANG_ENGLISH} "${NAME} requires 64-bit Windows."
LangString only64 ${LANG_SWEDISH} "${NAME} kräver 64-bitars Windows."
LangString only64 ${LANG_THAI} "${NAME} ต้องใช้ Windows 64 บิต"
LangString preparing ${LANG_ENGLISH} "Preparing and testing the program. This can take a minute ..."
LangString preparing ${LANG_SWEDISH} "Förbereder och provar programmet. Det kan ta en minut ..."
LangString preparing ${LANG_THAI} "กำลังเตรียมและทดสอบโปรแกรม อาจใช้เวลาประมาณหนึ่งนาที ..."
LangString failed ${LANG_ENGLISH} "The installation could not be completed:"
LangString failed ${LANG_SWEDISH} "Installationen kunde inte slutföras:"
LangString failed ${LANG_THAI} "ไม่สามารถติดตั้งให้เสร็จสมบูรณ์ได้:"
LangString warning ${LANG_ENGLISH} "The program is installed, but the test reported a problem:"
LangString warning ${LANG_SWEDISH} "Programmet är installerat, men provet hittade ett problem:"
LangString warning ${LANG_THAI} "ติดตั้งโปรแกรมแล้ว แต่การทดสอบพบปัญหา:"

; Flyttar undan den gamla versionen. Det går inte medan programmet är öppet, och då har inget ändrats ännu.
!macro MoveOldAway
    ${If} ${FileExists} "$INSTDIR\python\*.*"
        RMDir /r "$INSTDIR\python.old"
        ${Do}
            ClearErrors
            Rename "$INSTDIR\python" "$INSTDIR\python.old"
            ${IfNot} ${Errors}
                ${ExitDo}
            ${EndIf}
            ${If} ${Cmd} `MessageBox MB_RETRYCANCEL|MB_ICONEXCLAMATION "$(running)" /SD IDCANCEL IDCANCEL`
                SetErrorLevel 2
                Abort "$(running)"
            ${EndIf}
        ${Loop}
    ${EndIf}
!macroend

Function .onInit
    ${IfNot} ${RunningX64}
        MessageBox MB_OK|MB_ICONSTOP "$(only64)" /SD IDOK
        SetErrorLevel 2
        Quit
    ${EndIf}
FunctionEnd

Section
    SetOutPath "$INSTDIR"
    !insertmacro MoveOldAway
    RMDir /r "$INSTDIR\app"
    File /r "${STAGE}/*"
    RMDir /r "$INSTDIR\python.old"

    WriteUninstaller "$INSTDIR\Uninstall.exe"
    WriteRegStr HKCU "${UNINST}" DisplayName "${NAME}"
    WriteRegStr HKCU "${UNINST}" DisplayVersion "${VERSION}"
    WriteRegStr HKCU "${UNINST}" DisplayIcon "$INSTDIR\python\pythonw.exe"
    WriteRegStr HKCU "${UNINST}" InstallLocation "$INSTDIR"
    WriteRegStr HKCU "${UNINST}" UninstallString '"$INSTDIR\Uninstall.exe"'
    WriteRegStr HKCU "${UNINST}" QuietUninstallString '"$INSTDIR\Uninstall.exe" /S'
    WriteRegDWORD HKCU "${UNINST}" EstimatedSize ${SIZE_KB}
    WriteRegDWORD HKCU "${UNINST}" NoModify 1
    WriteRegDWORD HKCU "${UNINST}" NoRepair 1

    ; Arbetsmappen avgör var Python hittar programmet, även i genvägarna.
    SetOutPath "$INSTDIR\app"
    CreateShortcut "$DESKTOP\${NAME}.lnk" "$INSTDIR\python\pythonw.exe" "-E -s -m accountant"
    CreateShortcut "$SMPROGRAMS\${NAME}.lnk" "$INSTDIR\python\pythonw.exe" "-E -s -m accountant"

    ; Som update.ps1: kopiera databasen, migrera den och kontrollera resultatet.
    DetailPrint "$(preparing)"
    System::Call 'kernel32::SetEnvironmentVariable(t "PYTHONHOME", p 0)'
    System::Call 'kernel32::SetEnvironmentVariable(t "PYTHONPATH", p 0)'
    System::Call 'kernel32::SetEnvironmentVariable(t "PYTHONIOENCODING", t ":replace")'
    nsExec::ExecToStack '"$INSTDIR\python\python.exe" -s -m accountant --backup'
    Pop $0
    Pop $1
    ${If} $0 == 0
        nsExec::ExecToStack '"$INSTDIR\python\python.exe" -s -m accountant --init'
        Pop $0
        Pop $1
    ${EndIf}
    ${If} $0 != 0
        MessageBox MB_OK|MB_ICONSTOP "$(failed)$\r$\n$\r$\n$1" /SD IDOK
        SetErrorLevel 2
        Abort "$(failed) $1"
    ${EndIf}
    nsExec::ExecToStack '"$INSTDIR\python\python.exe" -s -m accountant --check'
    Pop $0
    Pop $1
    ${If} $0 != 0
        MessageBox MB_OK|MB_ICONEXCLAMATION "$(warning)$\r$\n$\r$\n$1" /SD IDOK
        SetErrorLevel 3
    ${EndIf}
SectionEnd

; Tar bara bort programmet. Bokföringen i %LOCALAPPDATA%\AccountantApp ligger kvar.
Section Uninstall
    SetOutPath "$TEMP"
    !insertmacro MoveOldAway
    RMDir /r "$INSTDIR\python.old"
    RMDir /r "$INSTDIR\app"
    Delete "$INSTDIR\Uninstall.exe"
    RMDir "$INSTDIR"
    Delete "$DESKTOP\${NAME}.lnk"
    Delete "$SMPROGRAMS\${NAME}.lnk"
    DeleteRegKey HKCU "${UNINST}"
SectionEnd
