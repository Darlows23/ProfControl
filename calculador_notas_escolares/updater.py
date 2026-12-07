"""Auxiliar de atualização do Prof.Control. Executado de uma pasta externa à instalação."""
import argparse
import ctypes
import shutil
import sqlite3
import subprocess
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path, PurePosixPath


def create_pre_update_database_backup(db_path: Path, backup_dir: Path) -> Path:
    """Cria e valida um backup independente; falha impede qualquer troca de arquivos."""
    if not db_path.is_file() or db_path.stat().st_size == 0:
        raise RuntimeError(f"Banco de dados não encontrado ou vazio: {db_path}")
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    final_path = backup_dir / f"ProfControl_pre_atualizacao_{stamp}.db"
    temp_path = backup_dir / f".{final_path.name}.tmp"
    source = destination = None
    try:
        source = sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True, timeout=30)
        destination = sqlite3.connect(temp_path, timeout=30)
        source.backup(destination)
        check = destination.execute("PRAGMA integrity_check").fetchone()
        if not check or check[0] != "ok":
            raise RuntimeError("O backup não passou na verificação de integridade do SQLite.")
        destination.close()
        destination = None
        source.close()
        source = None
        if not temp_path.is_file() or temp_path.stat().st_size == 0:
            raise RuntimeError("O arquivo de backup ficou vazio.")
        temp_path.replace(final_path)
        verify = sqlite3.connect(final_path.as_uri() + "?mode=ro", uri=True, timeout=30)
        try:
            check = verify.execute("PRAGMA integrity_check").fetchone()
            if not check or check[0] != "ok":
                raise RuntimeError("O backup final não passou na verificação de integridade.")
        finally:
            verify.close()
        return final_path
    except Exception:
        if destination is not None:
            destination.close()
        if source is not None:
            source.close()
        temp_path.unlink(missing_ok=True)
        final_path.unlink(missing_ok=True)
        raise


def wait_for_app(pid: int) -> None:
    """Aguarda o fechamento do processo principal sem encerrá-lo à força."""
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.restype = ctypes.c_void_p
    process = kernel32.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
    if not process:
        return
    try:
        result = kernel32.WaitForSingleObject(ctypes.c_void_p(process), 120000)
        if result != 0:
            raise RuntimeError("O Prof.Control ainda está aberto. Atualização cancelada.")
    finally:
        kernel32.CloseHandle(ctypes.c_void_p(process))


def extract_and_validate(archive: Path, staging: Path) -> None:
    """Extrai normalizando separadores Windows e bloqueando caminhos fora do staging."""
    with zipfile.ZipFile(archive) as zf:
        for member in zf.infolist():
            normalized = member.filename.replace("\\", "/")
            rel = PurePosixPath(normalized)
            if rel.is_absolute() or not rel.parts or any(part in ("..", "") for part in rel.parts):
                raise RuntimeError("Pacote contém caminho inválido.")
            target = staging.joinpath(*rel.parts)
            if member.is_dir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(member) as src, target.open("wb") as dst:
                shutil.copyfileobj(src, dst)
    if not (staging / "Prof.Control.exe").is_file():
        raise RuntimeError("Pacote inválido: Prof.Control.exe não está na raiz do ZIP.")
    if not (staging / "_internal").is_dir():
        raise RuntimeError("Pacote inválido: pasta _internal não encontrada.")



def refresh_shortcuts(exe_path: Path, work_dir: Path) -> None:
    """Atualiza o ícone dos atalhos existentes no Desktop e no Menu Iniciar."""
    script = work_dir / "refresh_profcontrol_shortcuts.ps1"
    script.write_text(r'''
param([string]$TargetExe)
$target = [System.IO.Path]::GetFullPath($TargetExe)
$shell = New-Object -ComObject WScript.Shell
$folders = @(
    [Environment]::GetFolderPath("Desktop"),
    [Environment]::GetFolderPath("Programs"),
    (Join-Path $env:APPDATA "Microsoft\Internet Explorer\Quick Launch\User Pinned\TaskBar"),
    [Environment]::GetFolderPath("CommonDesktopDirectory"),
    [Environment]::GetFolderPath("CommonPrograms")
)
$updated = 0
foreach ($folder in $folders) {
    if (-not (Test-Path -LiteralPath $folder)) { continue }
    Get-ChildItem -LiteralPath $folder -Filter "*.lnk" -File -Recurse -ErrorAction SilentlyContinue | ForEach-Object {
        try {
            $link = $shell.CreateShortcut($_.FullName)
            if ($link.TargetPath -and ([System.IO.Path]::GetFullPath($link.TargetPath) -ieq $target)) {
                $link.IconLocation = "$target,0"
                $link.Save()
                $updated++
            }
        } catch {}
    }
}
try {
    Add-Type -Namespace Win32 -Name Shell -MemberDefinition '[System.Runtime.InteropServices.DllImport("shell32.dll")] public static extern void SHChangeNotify(int eventId, uint flags, System.IntPtr item1, System.IntPtr item2);'
    [Win32.Shell]::SHChangeNotify(0x08000000, 0x0000, [IntPtr]::Zero, [IntPtr]::Zero)
} catch {}
if ($updated -eq 0) {
    $desktop = [Environment]::GetFolderPath("Desktop")
    $shortcutPath = Join-Path $desktop "Prof.Control.lnk"
    $link = $shell.CreateShortcut($shortcutPath)
    $link.TargetPath = $target
    $link.WorkingDirectory = Split-Path -Parent $target
    $link.IconLocation = "$target,0"
    $link.Save()
}
''', encoding="utf-8")
    try:
        result = subprocess.run(
            ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass",
             "-File", str(script), str(exe_path)],
            capture_output=True, text=True, timeout=45
        )
        if result.returncode != 0:
            print("Aviso: não foi possível atualizar os atalhos:", result.stderr[-1000:])
    except Exception as exc:
        print(f"Aviso: atualização do programa concluída, mas o atalho não foi atualizado: {exc}")
    finally:
        script.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--pid", type=int, required=True)
    parser.add_argument("--archive", required=True)
    parser.add_argument("--install-dir", required=True)
    parser.add_argument("--db-path", required=True)
    parser.add_argument("--backup-dir", required=True)
    args = parser.parse_args()

    install_dir = Path(args.install_dir).resolve()
    archive = Path(args.archive).resolve()
    db_path = Path(args.db_path).resolve()
    backup_dir = Path(args.backup_dir).resolve()
    if not install_dir.is_dir() or not archive.is_file():
        raise SystemExit("Pasta de instalação ou pacote de atualização inválido.")

    staging = Path(tempfile.mkdtemp(prefix="profcontrol_update_stage_"))
    backup = install_dir.parent / f"{install_dir.name}_backup_{datetime.now():%Y%m%d_%H%M%S_%f}"
    moved_old_install = False
    try:
        wait_for_app(args.pid)
        # O banco é validado e salvo antes de qualquer alteração na pasta do programa.
        database_backup = create_pre_update_database_backup(db_path, backup_dir)
        print(f"Backup do banco concluído e validado: {database_backup}")

        extract_and_validate(archive, staging)

        # O auxiliar está em %LOCALAPPDATA%\\Prof.Control\\updates, fora da pasta
        # que será renomeada. Isso evita bloquear a substituição no Windows.
        install_dir.rename(backup)
        moved_old_install = True
        shutil.copytree(staging, install_dir)

        exe = install_dir / "Prof.Control.exe"
        if not exe.is_file() or exe.stat().st_size == 0:
            raise RuntimeError("Executável não encontrado ou vazio após a atualização.")
        if not (install_dir / "_internal").is_dir():
            raise RuntimeError("Arquivos internos não encontrados após a atualização.")

        # Atualiza os atalhos existentes para que o Windows use o ícone do novo EXE.
        # A falha nesta etapa não desfaz uma instalação válida nem toca no banco.
        refresh_shortcuts(exe, staging)

        subprocess.Popen([str(exe)], cwd=str(install_dir))
        try:
            archive.unlink()
        except OSError:
            pass
        print(f"Atualização concluída. Instalação anterior preservada em: {backup}")
    except Exception as exc:
        if moved_old_install and backup.exists():
            if install_dir.exists():
                shutil.rmtree(install_dir, ignore_errors=True)
            backup.rename(install_dir)
        raise RuntimeError(f"Atualização cancelada. A instalação anterior foi preservada. Motivo: {exc}") from exc
    finally:
        shutil.rmtree(staging, ignore_errors=True)


if __name__ == "__main__":
    main()
