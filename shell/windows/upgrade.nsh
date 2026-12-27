; .onInit has restored the current user's install path by GUI initialization.
!define MUI_CUSTOMFUNCTION_GUIINIT MarginDetectUpgrade
Var MarginRelaunch
Var MarginLock

; Top-level hook after Tauri defines its variables and registry keys.
!macro NSIS_HOOK_PREFINISHPAGE
Function MarginCheckVersion
  ReadRegStr $ExistingVersion SHCTX "${UNINSTKEY}" "DisplayVersion"
  ${If} $ExistingVersion == ""
    ReadRegStr $0 SHCTX "${UNINSTKEY}" "UninstallString"
    ${If} $0 != ""
      MessageBox MB_ICONSTOP|MB_OK "Setup could not verify the installed Margin version. No changes were made." /SD IDOK
      SetErrorLevel 2
      Quit
    ${EndIf}
  ${Else}
    nsis_tauri_utils::SemverCompare "${VERSION}" $ExistingVersion
    Pop $VersionCompareResult
    ${If} $VersionCompareResult != "1"
    ${AndIf} $VersionCompareResult != "0"
      MessageBox MB_ICONSTOP|MB_OK "Install the same or a newer version of Margin." /SD IDOK
      SetErrorLevel 2
      Quit
    ${EndIf}
  ${EndIf}
FunctionEnd

Function MarginDetectUpgrade
  Call MarginCheckVersion
  ${If} $ExistingVersion != ""
    ${If} $PassiveMode != 1
    ${AndIfNot} ${Silent}
      ${GetOptions} $InstallerArgs "/R" $0
      ${If} ${Errors}
        StrCpy $MarginRelaunch 1
      ${EndIf}
    ${EndIf}
    ; Passive skips the wizard. Update tells PageLeaveReinstall never to uninstall.
    StrCpy $PassiveMode 1
    StrCpy $UpdateMode 1
  ${EndIf}
FunctionEnd
!macroend

!macro NSIS_HOOK_PREINSTALL
  ; Silent installs bypass GUI initialization.
  Call MarginCheckVersion
  System::Call 'kernel32::CreateMutexW(p 0, i 0, w "Local\${BUNDLEID}.upgrade") p .r0 ?e'
  Pop $1
  StrCpy $MarginLock $0
  ${If} $0 = 0
  ${OrIf} $1 = 183
    MessageBox MB_ICONSTOP|MB_OK "Another Margin setup may be running. Retry when it finishes." /SD IDOK
    Abort
  ${EndIf}

  ; Use the new shell's offline backup code before replacing installed files.
  InitPluginsDir
  File "/oname=$PLUGINSDIR\margin-prepare.exe" "${MAINBINARYSRCPATH}"
  margin_retry:
  ClearErrors
  ExecWait '"$PLUGINSDIR\margin-prepare.exe" --prepare-upgrade "$INSTDIR\."' $0
  ${If} ${Errors}
    StrCpy $0 1
  ${EndIf}
  ${If} $0 = 20
    MessageBox MB_RETRYCANCEL|MB_ICONEXCLAMATION "Finish any edits or recordings, choose Quit Margin from the system tray, then click Retry." /SD IDCANCEL IDRETRY margin_retry
    Abort
  ${ElseIf} $0 != 0
    MessageBox MB_ICONSTOP|MB_OK "Setup could not back up your Margin profile. Check disk space and permissions, then try again. Margin has not been replaced." /SD IDOK
    Abort
  ${EndIf}
!macroend

!macro NSIS_HOOK_POSTINSTALL
  System::Call 'kernel32::CloseHandle(p $MarginLock)'
  ${If} $MarginRelaunch = 1
    nsis_tauri_utils::RunAsUser "$INSTDIR\${MAINBINARYNAME}.exe" ""
  ${EndIf}
!macroend
