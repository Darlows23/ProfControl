"""Auxiliar de atualização do Prof.Control. Executado após o fechamento do app."""
import argparse
import shutil
import sqlite3
import subprocess
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path


def create_pre_update_database_backup(db_path: Path, backup_dir: Path) -> Path:
    """Cria e valida um backup independente; falha impede a atualização."""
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

        # Validação adicional após gravar o arquivo definitivo.
        with sqlite3.connect(final_path.as_uri() + "?mode=ro", uri=True, timeout=30) as verify:
            check = verify.execute("PRAGMA integrity_check").fetchone()
            if not check or check[0] != "ok":
                raise RuntimeError("O backup final não passou na verificação de integridade.")
        return final_path
    except Exception:
        if destination is not None:
            destination.close()
        if source is not None:
            source.close()
        temp_path.unlink(missing_ok=True)
        final_path.unlink(missing_ok=True)
        raise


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

    # Aguarda o encerramento normal do processo principal, sem encerrá-lo à força.
    import ctypes
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.restype = ctypes.c_void_p
    process = kernel32.OpenProcess(0x00100000, False, args.pid)  # SYNCHRONIZE
    if process:
        try:
            wait_result = kernel32.WaitForSingleObject(ctypes.c_void_p(process), 120000)
            if wait_result != 0:
                raise RuntimeError("O Prof.Control ainda está aberto. Atualização cancelada.")
        finally:
            kernel32.CloseHandle(ctypes.c_void_p(process))

    # Ponto obrigatório de segurança: nenhum arquivo do programa é substituído
    # antes que o banco tenha sido copiado e validado com sucesso.
    database_backup = create_pre_update_database_backup(db_path, backup_dir)
    print(f"Backup do banco concluído e validado: {database_backup}")

    backup = install_dir.parent / (install_dir.name + "_backup_update")
    staging = Path(tempfile.mkdtemp(prefix="profcontrol_update_"))
    try:
        with zipfile.ZipFile(archive) as zf:
            for member in zf.infolist():
                target = (staging / member.filename).resolve()
                if staging.resolve() not in target.parents and target != staging.resolve():
                    raise RuntimeError("Pacote contém caminho inválido.")
            zf.extractall(staging)

        # O ZIP de release contém os arquivos do diretório onedir diretamente.
        if backup.exists():
            shutil.rmtree(backup)
        shutil.copytree(install_dir, backup)
        for item in staging.iterdir():
            target = install_dir / item.name
            if target.is_dir():
                if target.exists():
                    shutil.rmtree(target)
                shutil.copytree(item, target)
            else:
                shutil.copy2(item, target)
        exe = install_dir / "Prof.Control.exe"
        if not exe.exists():
            raise RuntimeError("Executável não encontrado após atualização.")
        subprocess.Popen([str(exe)], cwd=str(install_dir))
    except Exception as exc:
        if backup.exists():
            if install_dir.exists():
                shutil.rmtree(install_dir)
            shutil.copytree(backup, install_dir)
        current_exe = install_dir / "Prof.Control.exe"
        if current_exe.exists():
            try:
                subprocess.Popen([str(current_exe)], cwd=str(install_dir))
            except Exception:
                pass
        raise RuntimeError(
            f"Atualização cancelada. O backup do banco foi preservado em {database_backup}. Motivo: {exc}"
        ) from exc
    finally:
        shutil.rmtree(staging, ignore_errors=True)
        try:
            archive.unlink()
        except OSError:
            pass


if __name__ == "__main__":
    main()
