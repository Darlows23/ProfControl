import sqlite3
import base64
import json
import shutil
import os
import sys
import subprocess
import ctypes
import hashlib
import zipfile
import threading
import urllib.request
import urllib.error
from tkinter import filedialog
from decimal import Decimal, ROUND_HALF_UP
from datetime import datetime, date
from pathlib import Path
import tkinter as tk
from tkinter import ttk, messagebox, simpledialog
import customtkinter as ctk
from PIL import Image

APP_VERSION = "1.4.6"  # corrige associação do botão de encerramento à janela principal
# Configure após criar o repositório público no GitHub (ex.: usuario/ProfControl).
GITHUB_REPOSITORY = "Darlows23/ProfControl"
UPDATE_MANIFEST_URL = f"https://raw.githubusercontent.com/{GITHUB_REPOSITORY}/main/latest.json"
APP_DIR = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent
# No PyInstaller em modo onedir, os arquivos --add-data ficam em _internal.
RESOURCE_DIR = Path(getattr(sys, "_MEIPASS", APP_DIR))
FONTS_DIR = RESOURCE_DIR / "fonts"
ICON_PATH = RESOURCE_DIR / "profcontrol.ico"
WATERMARK_PATH = RESOURCE_DIR / "profcontrol_watermark.png"

# Carrega as fontes privadas no Windows sem instalá-las permanentemente.
def load_bundled_fonts():
    if sys.platform != "win32":
        return []
    loaded = []
    try:
        gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
        for filename in ("KiriFont.ttf", "DroidSans.ttf", "DroidSans-Bold.ttf"):
            font_path = FONTS_DIR / filename
            if font_path.exists():
                result = gdi32.AddFontResourceExW(str(font_path), 0x10, 0)
                if result:
                    loaded.append(str(font_path))
        if loaded:
            try:
                user32 = ctypes.WinDLL("user32", use_last_error=True)
                WM_FONTCHANGE = 0x001D
                HWND_BROADCAST = 0xFFFF
                user32.SendMessageW(HWND_BROADCAST, WM_FONTCHANGE, 0, 0)
            except Exception:
                pass
    except Exception:
        pass
    return loaded

LOADED_PRIVATE_FONTS = load_bundled_fonts()

def get_user_data_dir():
    """Pasta gravável e independente da instalação do aplicativo."""
    if sys.platform == "win32":
        root = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    else:
        root = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    folder = root / "Prof.Control"
    folder.mkdir(parents=True, exist_ok=True)
    return folder

DATA_DIR = get_user_data_dir()
DB_PATH = DATA_DIR / "notas_escolares.db"
BACKUP_DIR = DATA_DIR / "backups"


def clear_year_data_cache(data_dir=DATA_DIR, backup_dir=BACKUP_DIR):
    """Remove backups locais e arquivos temporários/cache do Prof.Control."""
    errors = []
    for folder in (Path(backup_dir), Path(data_dir) / "updates", Path(data_dir) / "cache"):
        try:
            if folder.exists():
                shutil.rmtree(folder)
        except Exception as exc:
            errors.append(f"{folder.name}: {exc}")
    return errors

# Migração inicial: se houver banco antigo junto ao programa, copia-o
# para a pasta de dados do usuário sem sobrescrever um banco já existente.
legacy_db = APP_DIR / "notas_escolares.db"
if legacy_db.exists() and not DB_PATH.exists():
    shutil.copy2(legacy_db, DB_PATH)

ctk.set_appearance_mode("System")
ctk.set_default_color_theme("blue")
# Tipografia ampliada para facilitar a leitura em sala de aula.
ctk.set_widget_scaling(1.08)

class Database:
    def __init__(self, path=DB_PATH):
        self.path = Path(path)
        self.conn = sqlite3.connect(self.path)
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.last_backup_day = None
        # Só cria uma cópia extra quando este banco realmente precisa de migração.
        if self.path.exists() and self.path.stat().st_size > 0:
            existing_tables = {row[0] for row in self.conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )}
            needs_migration = False
            if "classes" in existing_tables:
                class_columns = {row[1] for row in self.conn.execute("PRAGMA table_info(classes)")}
                needs_migration = "subject" not in class_columns
            if "students" in existing_tables:
                student_columns = {row[1] for row in self.conn.execute("PRAGMA table_info(students)")}
                needs_migration = needs_migration or "observation" not in student_columns
            needs_migration = needs_migration or "app_settings" not in existing_tables
            if needs_migration:
                migration_backup_dir = self.path.parent / "backups"
                migration_backup_dir.mkdir(parents=True, exist_ok=True)
                migration_backup = migration_backup_dir / f"ProfControl_pre_migracao_{datetime.now():%Y%m%d_%H%M%S_%f}.db"
                backup_conn = sqlite3.connect(migration_backup)
                try:
                    self.conn.backup(backup_conn)
                    check = backup_conn.execute("PRAGMA integrity_check").fetchone()
                    if not check or check[0] != "ok":
                        raise RuntimeError("Não foi possível validar o backup anterior à migração.")
                finally:
                    backup_conn.close()
        self.create_tables()

    def automatic_backup(self):
        """Cria no máximo um backup automático por dia, antes da primeira alteração."""
        if not self.path.exists():
            return
        today = date.today().isoformat()
        if self.last_backup_day == today:
            return
        backup_dir = self.path.parent / "backups"
        backup_dir.mkdir(parents=True, exist_ok=True)
        target = backup_dir / f"notas_escolares_{today}.db"
        if not target.exists():
            backup_conn = sqlite3.connect(target)
            try:
                self.conn.backup(backup_conn)
            finally:
                backup_conn.close()
        self.last_backup_day = today

    @staticmethod
    def rounded_average(value):
        """Arredonda a média para número inteiro: 0,5 sobe; abaixo de 0,5 desce."""
        if value is None:
            return None
        return int(Decimal(str(value)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))

    def create_tables(self):
        self.conn.executescript("""
        CREATE TABLE IF NOT EXISTS classes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            school_year TEXT DEFAULT '',
            subject TEXT NOT NULL DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS app_settings (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS students (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            class_id INTEGER NOT NULL REFERENCES classes(id) ON DELETE CASCADE,
            name TEXT NOT NULL,
            observation TEXT NOT NULL DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS activities (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            class_id INTEGER NOT NULL REFERENCES classes(id) ON DELETE CASCADE,
            bimester INTEGER NOT NULL CHECK(bimester BETWEEN 1 AND 4),
            name TEXT NOT NULL,
            kind TEXT NOT NULL CHECK(kind IN ('regular', 'visto')),
            weight REAL NOT NULL DEFAULT 1 CHECK(weight > 0),
            max_vistos INTEGER,
            UNIQUE(class_id, bimester, name)
        );
        CREATE TABLE IF NOT EXISTS grades (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            activity_id INTEGER NOT NULL REFERENCES activities(id) ON DELETE CASCADE,
            student_id INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
            score REAL,
            vistos INTEGER,
            UNIQUE(activity_id, student_id)
        );
        CREATE TABLE IF NOT EXISTS closed_bimesters (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            class_id INTEGER NOT NULL,
            class_name TEXT NOT NULL,
            bimester INTEGER NOT NULL,
            school_year TEXT DEFAULT '',
            closed_at TEXT NOT NULL,
            snapshot TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS reopened_bimesters (
            class_id INTEGER NOT NULL,
            bimester INTEGER NOT NULL CHECK(bimester BETWEEN 1 AND 4),
            reopened_at TEXT NOT NULL,
            PRIMARY KEY(class_id, bimester)
        );
        CREATE TABLE IF NOT EXISTS bimester_activity (
            class_id INTEGER NOT NULL,
            bimester INTEGER NOT NULL CHECK(bimester BETWEEN 1 AND 4),
            last_interaction REAL NOT NULL,
            PRIMARY KEY(class_id, bimester)
        );
        """)
        # Migração segura para bancos criados na versão 0.1.
        student_columns = [row[1] for row in self.conn.execute("PRAGMA table_info(students)")]
        if "observation" not in student_columns:
            self.conn.execute("ALTER TABLE students ADD COLUMN observation TEXT NOT NULL DEFAULT ''")
        class_columns = [row[1] for row in self.conn.execute("PRAGMA table_info(classes)")]
        if "subject" not in class_columns:
            self.conn.execute("ALTER TABLE classes ADD COLUMN subject TEXT NOT NULL DEFAULT ''")
        self.conn.execute("CREATE TABLE IF NOT EXISTS app_settings (key TEXT PRIMARY KEY, value TEXT NOT NULL DEFAULT '')")

        # Migração aditiva: registra a última interação por turma/bimestre.
        # O histórico anterior à versão 1.4.2 não possui datas por lançamento;
        # os registros antigos são inicializados sem alterar notas ou atividades.
        self.conn.executescript("""
        CREATE TRIGGER IF NOT EXISTS trg_activity_insert_bimester
        AFTER INSERT ON activities BEGIN
            INSERT INTO bimester_activity(class_id,bimester,last_interaction)
            VALUES(NEW.class_id,NEW.bimester,julianday('now'))
            ON CONFLICT(class_id,bimester) DO UPDATE SET last_interaction=MAX(excluded.last_interaction,bimester_activity.last_interaction+0.00000001);
        END;
        CREATE TRIGGER IF NOT EXISTS trg_activity_update_bimester
        AFTER UPDATE ON activities BEGIN
            INSERT INTO bimester_activity(class_id,bimester,last_interaction)
            VALUES(OLD.class_id,OLD.bimester,julianday('now'))
            ON CONFLICT(class_id,bimester) DO UPDATE SET last_interaction=MAX(excluded.last_interaction,bimester_activity.last_interaction+0.00000001);
            INSERT INTO bimester_activity(class_id,bimester,last_interaction)
            VALUES(NEW.class_id,NEW.bimester,julianday('now'))
            ON CONFLICT(class_id,bimester) DO UPDATE SET last_interaction=MAX(excluded.last_interaction,bimester_activity.last_interaction+0.00000001);
        END;
        CREATE TRIGGER IF NOT EXISTS trg_activity_delete_bimester
        AFTER DELETE ON activities BEGIN
            INSERT INTO bimester_activity(class_id,bimester,last_interaction)
            VALUES(OLD.class_id,OLD.bimester,julianday('now'))
            ON CONFLICT(class_id,bimester) DO UPDATE SET last_interaction=MAX(excluded.last_interaction,bimester_activity.last_interaction+0.00000001);
        END;
        CREATE TRIGGER IF NOT EXISTS trg_grade_insert_bimester
        AFTER INSERT ON grades BEGIN
            INSERT INTO bimester_activity(class_id,bimester,last_interaction)
            SELECT class_id,bimester,julianday('now') FROM activities WHERE id=NEW.activity_id
            ON CONFLICT(class_id,bimester) DO UPDATE SET last_interaction=MAX(excluded.last_interaction,bimester_activity.last_interaction+0.00000001);
        END;
        CREATE TRIGGER IF NOT EXISTS trg_grade_update_bimester
        AFTER UPDATE ON grades BEGIN
            INSERT INTO bimester_activity(class_id,bimester,last_interaction)
            SELECT class_id,bimester,julianday('now') FROM activities WHERE id=OLD.activity_id
            ON CONFLICT(class_id,bimester) DO UPDATE SET last_interaction=MAX(excluded.last_interaction,bimester_activity.last_interaction+0.00000001);
            INSERT INTO bimester_activity(class_id,bimester,last_interaction)
            SELECT class_id,bimester,julianday('now') FROM activities WHERE id=NEW.activity_id
            ON CONFLICT(class_id,bimester) DO UPDATE SET last_interaction=MAX(excluded.last_interaction,bimester_activity.last_interaction+0.00000001);
        END;
        CREATE TRIGGER IF NOT EXISTS trg_grade_delete_bimester
        AFTER DELETE ON grades BEGIN
            INSERT INTO bimester_activity(class_id,bimester,last_interaction)
            SELECT class_id,bimester,julianday('now') FROM activities WHERE id=OLD.activity_id
            ON CONFLICT(class_id,bimester) DO UPDATE SET last_interaction=MAX(excluded.last_interaction,bimester_activity.last_interaction+0.00000001);
        END;
        CREATE TRIGGER IF NOT EXISTS trg_closed_insert_bimester
        AFTER INSERT ON closed_bimesters BEGIN
            INSERT INTO bimester_activity(class_id,bimester,last_interaction)
            VALUES(NEW.class_id,NEW.bimester,julianday('now'))
            ON CONFLICT(class_id,bimester) DO UPDATE SET last_interaction=MAX(excluded.last_interaction,bimester_activity.last_interaction+0.00000001);
        END;
        CREATE TRIGGER IF NOT EXISTS trg_closed_update_bimester
        AFTER UPDATE ON closed_bimesters BEGIN
            INSERT INTO bimester_activity(class_id,bimester,last_interaction)
            VALUES(NEW.class_id,NEW.bimester,julianday('now'))
            ON CONFLICT(class_id,bimester) DO UPDATE SET last_interaction=MAX(excluded.last_interaction,bimester_activity.last_interaction+0.00000001);
        END;
        CREATE TRIGGER IF NOT EXISTS trg_reopened_insert_bimester
        AFTER INSERT ON reopened_bimesters BEGIN
            INSERT INTO bimester_activity(class_id,bimester,last_interaction)
            VALUES(NEW.class_id,NEW.bimester,julianday('now'))
            ON CONFLICT(class_id,bimester) DO UPDATE SET last_interaction=MAX(excluded.last_interaction,bimester_activity.last_interaction+0.00000001);
        END;
        CREATE TRIGGER IF NOT EXISTS trg_reopened_update_bimester
        AFTER UPDATE ON reopened_bimesters BEGIN
            INSERT INTO bimester_activity(class_id,bimester,last_interaction)
            VALUES(NEW.class_id,NEW.bimester,julianday('now'))
            ON CONFLICT(class_id,bimester) DO UPDATE SET last_interaction=MAX(excluded.last_interaction,bimester_activity.last_interaction+0.00000001);
        END;
        """)

        # Reconstrói somente o índice de atividade para dados de versões anteriores.
        self.conn.execute("""
            INSERT OR IGNORE INTO bimester_activity(class_id,bimester,last_interaction)
            SELECT class_id,bimester,CAST(MAX(id) AS REAL)
            FROM activities GROUP BY class_id,bimester
            UNION
            SELECT class_id,bimester,CAST(MAX(id) AS REAL)
            FROM closed_bimesters GROUP BY class_id,bimester
            UNION
            SELECT class_id,bimester,CAST(rowid AS REAL)
            FROM reopened_bimesters
        """)
        self.conn.commit()

    def finalize_school_year(self):
        """Apaga registros escolares, preservando somente o cadastro do professor."""
        tables = (
            "grades", "activities", "students", "classes",
            "closed_bimesters", "reopened_bimesters", "bimester_activity",
        )
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            for table in tables:
                self.conn.execute(f"DELETE FROM {table}")
            self.conn.execute("DELETE FROM app_settings WHERE key <> ?", ("professor_name",))
            sequence_exists = self.conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='sqlite_sequence'"
            ).fetchone()
            if sequence_exists:
                placeholders = ",".join("?" for _ in tables)
                self.conn.execute(
                    f"DELETE FROM sqlite_sequence WHERE name IN ({placeholders})", tables
                )
            self.conn.commit()
        except Exception:
            self.conn.rollback()
            raise
        try:
            self.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        except sqlite3.DatabaseError:
            pass

    def latest_recorded_bimester(self, class_id):
        """Retorna o bimestre com registros que recebeu a interação mais recente."""
        row = self.conn.execute("""
            SELECT activity.bimester
            FROM bimester_activity AS activity
            WHERE activity.class_id=?
              AND (
                  EXISTS (SELECT 1 FROM activities a
                          WHERE a.class_id=activity.class_id AND a.bimester=activity.bimester)
                  OR EXISTS (SELECT 1 FROM closed_bimesters c
                             WHERE c.class_id=activity.class_id AND c.bimester=activity.bimester)
              )
            ORDER BY activity.last_interaction DESC, activity.bimester DESC
            LIMIT 1
        """, (class_id,)).fetchone()
        return int(row[0]) if row else 1

    def all(self, sql, params=()):
        return self.conn.execute(sql, params).fetchall()

    def run(self, sql, params=()):
        self.automatic_backup()
        cur = self.conn.execute(sql, params)
        self.conn.commit()
        return cur.lastrowid

    def is_bimester_closed(self, class_id, bimester):
        return self.conn.execute(
            "SELECT 1 FROM closed_bimesters WHERE class_id=? AND bimester=? "
            "AND NOT EXISTS (SELECT 1 FROM reopened_bimesters r WHERE r.class_id=? AND r.bimester=?) LIMIT 1",
            (class_id, bimester, class_id, bimester)
        ).fetchone() is not None

    def move_activities_to_bimester(self, class_id, source_bimester, target_bimester):
        """Transfere atividades e seus lançamentos preservando IDs e notas."""
        if source_bimester == target_bimester:
            return 0
        if self.is_bimester_closed(class_id, source_bimester) or self.is_bimester_closed(class_id, target_bimester):
            raise ValueError("Não é possível mover notas de ou para um bimestre fechado.")
        activities = self.all("SELECT id,name FROM activities WHERE class_id=? AND bimester=?",
                              (class_id, source_bimester))
        if not activities:
            raise ValueError("Não há atividades no bimestre selecionado.")
        target_names = {row[0] for row in self.all(
            "SELECT name FROM activities WHERE class_id=? AND bimester=?",
            (class_id, target_bimester))}
        conflicts = [name for _aid, name in activities if name in target_names]
        if conflicts:
            raise ValueError("Já existe atividade com o mesmo nome no bimestre de destino: " + ", ".join(conflicts))
        # Backup exclusivo da operação: precisa refletir o estado imediatamente anterior
        # à transferência, mesmo que já exista um backup diário mais antigo.
        backup_dir = self.path.parent / "backups"
        backup_dir.mkdir(parents=True, exist_ok=True)
        backup_path = backup_dir / f"ProfControl_pre_alteracao_bimestre_{datetime.now():%Y%m%d_%H%M%S_%f}.db"
        backup_conn = sqlite3.connect(backup_path)
        try:
            self.conn.backup(backup_conn)
            integrity = backup_conn.execute("PRAGMA integrity_check").fetchone()
            if not integrity or integrity[0] != "ok":
                raise RuntimeError("O backup anterior à alteração não passou na verificação de integridade.")
        except Exception:
            backup_conn.close()
            backup_path.unlink(missing_ok=True)
            raise
        finally:
            if backup_conn:
                backup_conn.close()
        try:
            self.conn.execute("BEGIN IMMEDIATE")
            self.conn.execute("UPDATE activities SET bimester=? WHERE class_id=? AND bimester=?",
                              (target_bimester, class_id, source_bimester))
            self.conn.commit()
        except Exception:
            self.conn.rollback()
            raise
        return len(activities)

    def average(self, student_id, class_id, bimester):
        rows = self.all("""SELECT a.weight, a.kind, a.max_vistos, g.score, g.vistos
                         FROM activities a LEFT JOIN grades g
                         ON g.activity_id=a.id AND g.student_id=?
                         WHERE a.class_id=? AND a.bimester=?""",
                        (student_id, class_id, bimester))
        weighted_sum = 0.0
        total_weight = 0.0
        for weight, kind, max_vistos, score, vistos in rows:
            if kind == 'visto':
                # Atividade sem lançamento conta como zero e participa do peso da média.
                grade = max(0, min(10, ((vistos or 0) / max_vistos) * 10)) if max_vistos else 0
            else:
                # Nota ainda não lançada equivale a zero; ao lançar, substitui este zero.
                grade = max(0, min(10, score if score is not None else 0))
            weighted_sum += grade * weight
            total_weight += weight
        return (weighted_sum / total_weight) if total_weight else None

class App(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.db = Database()
        self.title("Prof.Control — Controle de Notas Escolares")
        if ICON_PATH.exists():
            try:
                self.iconbitmap(default=str(ICON_PATH))
            except tk.TclError:
                pass
        self.geometry("1500x900")
        self.minsize(1050, 650)
        # Maximiza automaticamente no Windows; o layout usa expansão proporcional.
        try:
            self.state("zoomed")
        except tk.TclError:
            pass
        # Reaplica a maximização após o Windows concluir a criação da janela.
        # Isso evita que a janela abra restaurada após uma atualização automática.
        self.after(200, self._maximize_main_window)
        self.bind("<F11>", self.toggle_fullscreen)
        self.fullscreen = False
        self.current_class_id = None
        self.current_bimester = tk.IntVar(value=1)
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)
        self.build_sidebar()
        self.content = ctk.CTkFrame(self, corner_radius=0, fg_color="transparent")
        self.content.grid(row=0, column=1, sticky="nsew", padx=24, pady=22)
        self.show_home()
        self.after(250, self.ensure_teacher_name)
        self.pending_update = None
        self.update_check_running = False
        self.protocol("WM_DELETE_WINDOW", self.close_app)
        self.after(1800, self.check_for_updates)

    def check_for_updates(self, manual=False):
        """Verifica atualizações com tentativas e fontes alternativas; nunca interfere nos dados."""
        if self.update_check_running:
            if manual:
                self.show_notice("Verificação em andamento", "O Prof.Control já está consultando o servidor. Aguarde alguns instantes.", parent=self)
            return
        if GITHUB_REPOSITORY.startswith("SEU_USUARIO/"):
            if manual:
                self.show_notice("Atualização indisponível", "O endereço do repositório ainda não foi configurado.", parent=self)
            return
        self.update_check_running = True

        def worker():
            errors = []
            manifest = None
            sources = [
                UPDATE_MANIFEST_URL + "?nocache=" + str(int(datetime.now().timestamp())),
                f"https://api.github.com/repos/{GITHUB_REPOSITORY}/contents/latest.json?ref=main"
            ]
            for source in sources:
                try:
                    headers = {
                        "User-Agent": "ProfControl-Updater/1.4.4",
                        "Accept": "application/vnd.github+json",
                        "Cache-Control": "no-cache",
                        "Pragma": "no-cache"
                    }
                    request = urllib.request.Request(source, headers=headers)
                    with urllib.request.urlopen(request, timeout=20) as response:
                        payload = response.read()
                    if "api.github.com" in source:
                        api_data = json.loads(payload.decode("utf-8"))
                        payload = base64.b64decode(api_data["content"])
                    candidate = json.loads(payload.decode("utf-8-sig"))
                    version = str(candidate.get("version", "")).strip()
                    url = str(candidate.get("url", "")).strip()
                    digest = str(candidate.get("sha256", "")).strip().lower()
                    if not version or not url.startswith("https://") or len(digest) != 64 or any(ch not in "0123456789abcdef" for ch in digest):
                        raise ValueError("O arquivo de atualização está incompleto ou inválido.")
                    manifest = candidate
                    break
                except Exception as exc:
                    errors.append(f"{source.split('?')[0]}: {exc}")

            if manifest:
                latest = str(manifest["version"])
                if self.version_tuple(latest) > self.version_tuple(APP_VERSION):
                    self.pending_update = manifest
                    self.after(0, lambda v=latest, m=manifest: self.show_update_notice(v, m.get("release_notes", "")))
                elif manual:
                    self.after(0, lambda v=latest: self.show_notice(
                        "Prof.Control atualizado",
                        f"Você já está usando a versão mais recente ({APP_VERSION}).",
                        parent=self
                    ))
            else:
                detail = errors[-1] if errors else "O servidor não retornou um arquivo válido."
                self.last_update_check_error = detail
                if manual:
                    self.after(0, lambda d=detail: self.show_notice(
                        "Não foi possível verificar",
                        "O Prof.Control continua funcionando normalmente e nenhum dado foi alterado.\n\n"
                        "Não foi possível consultar o servidor de atualização. Verifique a conexão e tente novamente.\n\n"
                        f"Detalhe técnico: {d}",
                        parent=self
                    ))
            self.update_check_running = False

        threading.Thread(target=worker, daemon=True).start()

    @staticmethod
    def version_tuple(value):
        try:
            return tuple(int(part) for part in str(value).split(".")[:3])
        except ValueError:
            return (0, 0, 0)

    def show_update_notice(self, version, notes):
        if not self.winfo_exists():
            return
        self.show_notice("Atualização disponível",
            f"A versão {version} está disponível.\n\nO Prof.Control fará o download em segundo plano e aplicará a atualização quando você fechar o programa.\n\n"
            f"Novidades: {notes or 'Melhorias e correções.'}", parent=self)
        threading.Thread(target=self.download_update, daemon=True).start()

    def download_update(self):
        """Baixa o ZIP e confere SHA-256 antes de marcar a atualização como pronta."""
        try:
            manifest = self.pending_update
            if not manifest:
                return
            url = manifest["url"]
            expected = str(manifest["sha256"]).lower()
            request = urllib.request.Request(url, headers={"User-Agent": "ProfControl-Updater"})
            with urllib.request.urlopen(request, timeout=30) as response:
                payload = response.read()
            digest = hashlib.sha256(payload).hexdigest()
            if digest != expected:
                raise ValueError("A verificação de integridade do arquivo falhou.")
            update_dir = DATA_DIR / "updates"
            update_dir.mkdir(parents=True, exist_ok=True)
            archive = update_dir / f"ProfControl_update_{manifest['version']}.zip"
            archive.write_bytes(payload)
            self.pending_update["downloaded_archive"] = str(archive)
            self.after(0, lambda: self.show_notice("Atualização pronta",
                "A atualização foi baixada e validada. Ela será instalada quando você fechar o Prof.Control.", parent=self))
        except Exception as exc:
            error_text = str(exc)
            self.after(0, lambda msg=error_text: self.show_notice("Atualização não concluída",
                f"Não foi possível preparar a atualização. O programa continuará funcionando normalmente.\n\n{msg}", parent=self))

    def close_app(self):
        """Fecha o banco e inicia o auxiliar elevado somente se houver atualização pronta."""
        archive = (self.pending_update or {}).get("downloaded_archive")
        try:
            self.db.conn.commit()
            self.db.conn.close()
        except Exception:
            pass
        if archive and sys.platform == "win32" and getattr(sys, "frozen", False):
            update_dir = DATA_DIR / "updates"
            update_dir.mkdir(parents=True, exist_ok=True)
            helper = update_dir / "ProfControlUpdater_1.2.4.exe"
            try:
                # Extrai o auxiliar NOVO do próprio ZIP validado. Ele roda fora
                # da pasta de instalação, portanto não bloqueia a troca dos arquivos.
                with zipfile.ZipFile(archive, "r") as package:
                    helper_bytes = package.read("ProfControlUpdater.exe")
                if not helper_bytes:
                    raise RuntimeError("Auxiliar de atualização ausente no pacote.")
                helper.write_bytes(helper_bytes)
            except Exception as copy_error:
                self.show_notice(
                    "Atualização pendente",
                    f"Não foi possível preparar o auxiliar de atualização. Nenhum arquivo foi alterado.\\n\\n{copy_error}",
                    parent=self
                )
                helper = None
            if helper and helper.exists():
                params = f'--pid {os.getpid()} --archive "{archive}" --install-dir "{APP_DIR}" --db-path "{DB_PATH}" --backup-dir "{BACKUP_DIR}"'
                try:
                    result = ctypes.windll.shell32.ShellExecuteW(None, "runas", str(helper), params, str(update_dir), 1)
                    if result <= 32:
                        self.show_notice(
                            "Atualização pendente",
                            "O Windows não iniciou o atualizador. Nenhum arquivo do programa foi alterado. "
                            "Você pode tentar novamente ao fechar o Prof.Control.",
                            parent=self
                        )
                except Exception as exc:
                    self.show_notice(
                        "Atualização pendente",
                        f"Não foi possível iniciar o atualizador. Nenhum arquivo do programa foi alterado.\\n\\n{exc}",
                        parent=self
                    )
        self.destroy()

    def center_dialog(self, dialog, owner=None):
        dialog.update_idletasks()
        target = owner if owner is not None and owner.winfo_exists() else self
        target.update_idletasks()
        width, height = dialog.winfo_width(), dialog.winfo_height()
        x = target.winfo_rootx() + (target.winfo_width() - width) // 2
        y = target.winfo_rooty() + (target.winfo_height() - height) // 2
        screen_w, screen_h = dialog.winfo_screenwidth(), dialog.winfo_screenheight()
        x = max(0, min(x, screen_w - width))
        y = max(0, min(y, screen_h - height))
        dialog.geometry(f"+{x}+{y}")

    def ensure_teacher_name(self):
        row = self.db.all("SELECT value FROM app_settings WHERE key=?", ("professor_name",))
        if not row or not row[0][0].strip():
            self.edit_professor_name(first_setup=True)

    def edit_professor_name(self, first_setup=False):
        dialog = ctk.CTkToplevel(self)
        dialog.title("Identificação do professor")
        dialog.geometry("540x250")
        dialog.transient(self)
        ctk.CTkLabel(dialog, text="Nome do professor", font=ctk.CTkFont(size=22, weight="bold")).pack(pady=(22, 8))
        ctk.CTkLabel(dialog, text="Este nome aparecerá nos novos fechamentos e PDFs.", font=ctk.CTkFont(size=15)).pack(pady=4)
        entry = ctk.CTkEntry(dialog, width=420, height=42, placeholder_text="Nome completo")
        entry.pack(pady=12)
        row = self.db.all("SELECT value FROM app_settings WHERE key=?", ("professor_name",))
        if row:
            entry.insert(0, row[0][0])
        def save():
            name = entry.get().strip()
            if not name:
                return
            self.db.run("INSERT INTO app_settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", ("professor_name", name))
            dialog.destroy()
        ctk.CTkButton(dialog, text="Salvar", width=160, height=42, command=save).pack(pady=10)
        dialog.protocol("WM_DELETE_WINDOW", lambda: dialog.destroy() if not first_setup else None)
        self.center_dialog(dialog, self)
        dialog.grab_set()
        dialog.wait_window()
        if first_setup:
            check = self.db.all("SELECT value FROM app_settings WHERE key=?", ("professor_name",))
            if not check or not check[0][0].strip():
                self.after(300, lambda: self.edit_professor_name(first_setup=True))

    def show_settings(self):
        self.clear_content()
        self.heading("Configurações", "Identificação, atualizações e segurança dos seus dados.")
        row = self.db.all("SELECT value FROM app_settings WHERE key=?", ("professor_name",))
        current = row[0][0] if row else "Não informado"

        panel = ctk.CTkFrame(self.content, corner_radius=12)
        panel.pack(fill="x", pady=(4, 14))
        ctk.CTkLabel(panel, text="Professor responsável", font=ctk.CTkFont(size=19, weight="bold")).pack(anchor="w", padx=18, pady=(18, 4))
        ctk.CTkLabel(panel, text=current, font=ctk.CTkFont(size=16)).pack(anchor="w", padx=18, pady=4)
        ctk.CTkButton(panel, text="Editar nome do professor", command=self.edit_professor_name).pack(anchor="w", padx=18, pady=(8, 18))

        updates = ctk.CTkFrame(self.content, corner_radius=12)
        updates.pack(fill="x", pady=(0, 14))
        ctk.CTkLabel(updates, text="Atualizações do programa", font=ctk.CTkFont(size=19, weight="bold")).pack(anchor="w", padx=18, pady=(16, 4))
        ctk.CTkLabel(updates, text="O Prof.Control verifica atualizações automaticamente ao iniciar. Você também pode solicitar uma verificação manual.", font=ctk.CTkFont(size=14), wraplength=850, justify="left").pack(anchor="w", padx=18, pady=4)
        ctk.CTkButton(updates, text="Verificar atualizações agora", command=lambda: self.check_for_updates(manual=True)).pack(anchor="w", padx=18, pady=(8, 18))

        backups = ctk.CTkFrame(self.content, corner_radius=12)
        backups.pack(fill="x", pady=(0, 14))
        ctk.CTkLabel(backups, text="Backup e restauração", font=ctk.CTkFont(size=19, weight="bold")).pack(anchor="w", padx=18, pady=(16, 4))
        ctk.CTkLabel(backups, text="Crie uma cópia de segurança ou restaure seus dados a partir de um backup anterior.", font=ctk.CTkFont(size=14), wraplength=850, justify="left").pack(anchor="w", padx=18, pady=4)
        ctk.CTkLabel(backups, text=f"Banco de dados: {DB_PATH}", font=ctk.CTkFont(size=12), wraplength=850, justify="left", text_color="gray65").pack(anchor="w", padx=18, pady=(4, 2))

        def make_backup():
            BACKUP_DIR.mkdir(parents=True, exist_ok=True)
            suggested = BACKUP_DIR / f"ProfControl_backup_{datetime.now():%Y%m%d_%H%M%S}.db"
            target = filedialog.asksaveasfilename(
                parent=self, title="Salvar backup do Prof.Control",
                initialdir=str(BACKUP_DIR), initialfile=suggested.name,
                defaultextension=".db", filetypes=[("Banco SQLite", "*.db"), ("Todos os arquivos", "*.*")]
            )
            if not target:
                return
            dest = sqlite3.connect(target)
            try:
                self.db.conn.backup(dest)
            finally:
                dest.close()
            self.show_notice("Backup concluído", f"Cópia salva em:\\n{target}", parent=self)

        def restore_backup():
            source = filedialog.askopenfilename(
                parent=self, title="Selecionar backup para restaurar",
                filetypes=[("Banco SQLite", "*.db"), ("Todos os arquivos", "*.*")]
            )
            if not source:
                return
            if Path(source).resolve() == DB_PATH.resolve():
                self.show_notice("Arquivo inválido", "Selecione um backup diferente do banco em uso.", parent=self)
                return
            try:
                test = sqlite3.connect(f"file:{Path(source).resolve().as_posix()}?mode=ro", uri=True)
                check = test.execute("PRAGMA quick_check").fetchone()[0]
                tables = {r[0] for r in test.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                test.close()
                required = {"classes", "students", "activities", "grades", "closed_bimesters"}
                if check != "ok" or not required.issubset(tables):
                    raise ValueError("O arquivo não parece ser um backup válido do Prof.Control.")
            except Exception as exc:
                self.show_notice("Não foi possível restaurar", str(exc), parent=self)
                return
            if not self.confirm_action(
                "Confirmar restauração",
                "A restauração substituirá os dados atuais. Será criado um backup automático do estado atual. Continuar?",
                parent=self, confirm_text="Restaurar dados", danger=True
            ):
                return
            try:
                self.db.automatic_backup()
                source_conn = sqlite3.connect(source)
                try:
                    source_conn.backup(self.db.conn)
                finally:
                    source_conn.close()
                self.db.conn.commit()
                self.show_notice("Restauração concluída", "Os dados foram restaurados com sucesso.", parent=self)
                self.show_settings()
            except Exception as exc:
                self.show_notice("Erro na restauração", str(exc), parent=self)

        actions = ctk.CTkFrame(backups, fg_color="transparent")
        actions.pack(fill="x", padx=18, pady=(10, 8))
        ctk.CTkButton(actions, text="Criar backup agora", height=42, command=make_backup).pack(side="left", padx=(0, 8))
        ctk.CTkButton(actions, text="Selecionar backup e restaurar", height=42,
                      fg_color="#8A5A32", hover_color="#704726", command=restore_backup).pack(side="left", padx=8)
        ctk.CTkLabel(backups, text=f"Backups automáticos: {BACKUP_DIR}", font=ctk.CTkFont(size=12), wraplength=850, justify="left", text_color="gray65").pack(anchor="w", padx=18, pady=(2, 16))

    def render_year_end_action(self, parent):
        """Exibe a ação de encerramento anual em uma área própria e bem destacada."""
        panel = ctk.CTkFrame(
            parent, corner_radius=14, border_width=2,
            border_color="#B54735", fg_color=("#FFF4F2", "#2B2022")
        )
        panel.pack(fill="x", pady=(16, 18))
        ctk.CTkLabel(
            panel, text="ENCERRAMENTO DO ANO LETIVO",
            font=ctk.CTkFont(size=18, weight="bold"), text_color=("#842F28", "#F2B8B2")
        ).pack(anchor="w", padx=20, pady=(16, 4))
        ctk.CTkLabel(
            panel,
            text="Conclua o ano e prepare o Prof.Control para um novo ciclo. Esta ação apaga os registros escolares e os backups locais, mantendo o cadastro do professor.",
            font=ctk.CTkFont(size=14), wraplength=980, justify="left"
        ).pack(anchor="w", padx=20, pady=(2, 12))
        ctk.CTkButton(
            panel, text="⏹  FINALIZAR ANO LETIVO", height=54, width=330,
            fg_color="#A83232", hover_color="#842626",
            text_color="#FFFFFF", font=ctk.CTkFont(size=17, weight="bold"),
            command=self.finalize_school_year
        ).pack(anchor="w", padx=20, pady=(0, 18))

    def finalize_school_year(self):
        warning = (
            "ATENÇÃO: esta ação apagará definitivamente os registros escolares deste Prof.Control.\n\n"
            "Serão excluídos: turmas, alunos, observações, atividades, notas, vistos, "
            "histórico de bimestres fechados/reabertos e todos os backups guardados na pasta local do Prof.Control (automáticos ou salvos nela). "
            "Também serão removidos os arquivos temporários de atualização e cache.\n\n"
            "Somente o cadastro do professor será preservado. A estrutura do programa e suas configurações essenciais continuarão funcionando.\n\n"
            "Depois da confirmação, os dados apagados e os backups guardados na pasta local não poderão ser recuperados pelo Prof.Control. "
            "Cópias exportadas manualmente para outros locais não são alcançadas por esta operação.\n\n"
            "Deseja realmente iniciar um novo ano letivo?"
        )
        if not self.confirm_action(
            "Finalizar ano letivo", warning, parent=self,
            confirm_text="Apagar registros e finalizar", danger=True
        ):
            return
        try:
            self.db.finalize_school_year()
            cache_errors = clear_year_data_cache()
            self.current_class_id = None
            self.current_bimester.set(1)
            self.show_home()
            message = (
                "O ano letivo foi encerrado e os registros escolares deste Prof.Control foram apagados. "
                "Seu cadastro de professor foi preservado.\n\n"
                "Boas férias e um merecido recesso! Que este período renove suas energias, "
                "alimente seus sonhos e fortaleça sua paixão por ensinar. "
                "Cada conhecimento compartilhado ajuda a transformar vidas e construir futuros.\n\n"
                "Obrigado por fazer a diferença. Até o próximo ano letivo!"
            )
            if cache_errors:
                message += "\n\nAlguns arquivos temporários não puderam ser removidos:\n" + "\n".join(cache_errors)
            self.show_notice("Boas férias!", message, parent=self)
        except Exception as exc:
            self.show_notice(
                "Não foi possível finalizar o ano letivo",
                "O Prof.Control encontrou um problema durante a operação. Verifique os dados antes de tentar novamente.\n\n"
                + str(exc), parent=self
            )

    def show_notice(self, title, message, parent=None):
        import textwrap
        owner = parent or self
        dialog = ctk.CTkToplevel(owner)
        dialog.title(title)
        dialog.transient(owner)
        dialog.resizable(False, False)
        title_text = str(title).lower()
        if any(word in title_text for word in ("erro", "inválido", "falha")):
            symbol, accent = "✕", "#B54735"
        elif any(word in title_text for word in ("atenção", "aviso", "pendente", "fechado")):
            symbol, accent = "⚠", "#B7791F"
        else:
            symbol, accent = "✓", "#287A4B"
        wrapped = "\n".join(textwrap.fill(line, width=68) if line else "" for line in str(message).splitlines())
        lines = max(1, len(wrapped.splitlines()))
        longest = max((len(line) for line in wrapped.splitlines()), default=35)
        width = min(760, max(480, int(longest * 8) + 100))
        height = min(620, max(240, 175 + lines * 25))
        ctk.CTkLabel(dialog, text=symbol, text_color=accent, font=ctk.CTkFont(size=38, weight="bold")).pack(pady=(18, 2))
        ctk.CTkLabel(dialog, text=title, text_color="#17243A", font=ctk.CTkFont(size=22, weight="bold")).pack(pady=(0, 8))
        ctk.CTkLabel(dialog, text=wrapped, justify="center", font=ctk.CTkFont(size=16), wraplength=width-60).pack(fill="both", expand=True, padx=28, pady=8)
        ctk.CTkButton(dialog, text="OK", width=150, height=42, fg_color=accent, hover_color=accent, font=ctk.CTkFont(size=15), command=dialog.destroy).pack(pady=(8, 18))
        dialog.geometry(f"{width}x{height}")
        self.center_dialog(dialog, owner)
        dialog.grab_set()
        dialog.bind("<Return>", lambda _e: dialog.destroy())
        dialog.bind("<Escape>", lambda _e: dialog.destroy())
        dialog.wait_window()

    def confirm_action(self, title, message, parent=None, confirm_text="Confirmar", danger=False):
        """Confirmações maiores, legíveis e consistentes com a identidade visual."""
        owner = parent or self
        dialog = ctk.CTkToplevel(owner)
        dialog.title(title)
        import textwrap
        raw_lines = str(message).splitlines() or [str(message)]
        longest_line = max((len(line) for line in raw_lines), default=40)
        dialog_width = min(760, max(500, int(min(longest_line, 82) * 8) + 100))
        wrap_chars = max(42, int((dialog_width - 76) / 8))
        wrapped_message = "\n".join(textwrap.fill(line, width=wrap_chars) if line else "" for line in raw_lines)
        message_lines = max(1, len(wrapped_message.splitlines()))
        dialog_height = min(620, max(290, 205 + message_lines * 24))
        dialog.geometry(f"{dialog_width}x{dialog_height}")
        dialog.minsize(500, 290)
        dialog.transient(owner)
        dialog.grab_set()
        result = {"confirmed": False}
        icon_color = "#B54735" if danger else "#287A4B"
        symbol = "⚠" if danger else "✓"
        ctk.CTkLabel(dialog, text=symbol, text_color=icon_color, font=ctk.CTkFont(size=38, weight="bold")).pack(pady=(22, 4))
        ctk.CTkLabel(dialog, text=title, font=ctk.CTkFont(size=22, weight="bold"), text_color="#17243A").pack(pady=(0, 8))
        ctk.CTkLabel(dialog, text=wrapped_message, font=ctk.CTkFont(size=16), wraplength=dialog_width-76, justify="center").pack(fill="both", expand=True, padx=28, pady=8)
        actions = ctk.CTkFrame(dialog, fg_color="transparent")
        actions.pack(fill="x", padx=24, pady=(8, 20))
        def finish(value):
            result["confirmed"] = value
            dialog.grab_release()
            dialog.destroy()
        ctk.CTkButton(actions, text="Cancelar", height=46, font=ctk.CTkFont(size=15), fg_color="#64748B", hover_color="#475569", command=lambda: finish(False)).pack(side="left", expand=True, fill="x", padx=(0, 8))
        ctk.CTkButton(actions, text=confirm_text, height=46, font=ctk.CTkFont(size=15, weight="bold"), fg_color="#B54735" if danger else "#287A4B", hover_color="#923B2D" if danger else "#1F603A", command=lambda: finish(True)).pack(side="left", expand=True, fill="x", padx=(8, 0))
        dialog.protocol("WM_DELETE_WINDOW", lambda: finish(False))
        dialog.bind("<Escape>", lambda _event: finish(False))
        self.center_dialog(dialog, owner)
        dialog.wait_window()
        return result["confirmed"]

    def _maximize_main_window(self):
        try:
            self.state("zoomed")
        except tk.TclError:
            pass

    def toggle_fullscreen(self, _event=None):
        self.fullscreen = not self.fullscreen
        self.attributes("-fullscreen", self.fullscreen)

    def build_sidebar(self):
        side = ctk.CTkFrame(self, width=270, corner_radius=0, fg_color="#17243A")
        side.grid(row=0, column=0, sticky="nsew")
        side.grid_propagate(False)
        side.grid_rowconfigure(9, weight=1)
        ctk.CTkLabel(side, text="Prof.Control", text_color="#F4F7FB", font=ctk.CTkFont(family="KiriFont", size=24),
                     anchor="center").grid(row=0, column=0, padx=10, pady=(30, 10), sticky="ew")
        ctk.CTkLabel(side, text="GESTÃO DE NOTAS ESCOLARES", text_color="#9EADC2",
                     font=ctk.CTkFont(family="Droid Sans", size=12, weight="bold"), anchor="center").grid(row=1, column=0, padx=10, pady=(0, 28), sticky="ew")
        for i, (symbol, label, command) in enumerate([
            ("⌂", "Início", self.show_home),
            ("▦", "Turmas", self.show_classes),
            ("✎", "Lançamento de notas", self.show_grades),
            ("▣", "Bimestres fechados", self.show_closed_bimesters),
            ("⚙", "Configurações", self.show_settings),
        ], start=2):
            ctk.CTkButton(side, text=f"{symbol}   {label}", anchor="w", height=54, corner_radius=10,
                          fg_color="transparent", hover_color="#2B3D59", text_color="#E8EEF7",
                          font=ctk.CTkFont(size=15, weight="bold"), command=command).grid(row=i, column=0, padx=10, pady=5, sticky="ew")
        self.sidebar_logo_image = None
        if WATERMARK_PATH.exists():
            try:
                logo_source = Image.open(WATERMARK_PATH).convert("RGBA")
                self.sidebar_logo_image = ctk.CTkImage(light_image=logo_source, dark_image=logo_source, size=(70, 70))
                ctk.CTkLabel(side, text="", image=self.sidebar_logo_image).grid(row=9, column=0, padx=12, pady=(0, 4), sticky="s")
            except Exception:
                pass
        ctk.CTkLabel(side, text=f"VERSÃO {APP_VERSION}", text_color="#8292A9", font=ctk.CTkFont(size=12, weight="bold")).grid(row=10, column=0, padx=15, pady=18, sticky="s")

    def show_backup(self):
        self.clear_content()
        self.heading("Backup e restauração", "Proteja suas turmas, alunos, notas e registros fechados.")
        info = ctk.CTkFrame(self.content, corner_radius=12)
        info.pack(fill="x", pady=(4, 14))
        ctk.CTkLabel(info, text=f"Banco de dados atual: {DB_PATH}", wraplength=850,
                     justify="left", font=ctk.CTkFont(size=13)).pack(anchor="w", padx=18, pady=14)
        ctk.CTkLabel(self.content, text="Criar cópia de segurança",
                     font=ctk.CTkFont(size=20, weight="bold")).pack(anchor="w", pady=(8, 4))
        ctk.CTkLabel(self.content, text="Gera uma cópia consistente do banco, mesmo com o programa aberto.",
                     text_color="gray65").pack(anchor="w", pady=(0, 8))

        def make_backup():
            from tkinter import filedialog
            BACKUP_DIR.mkdir(parents=True, exist_ok=True)
            suggested = BACKUP_DIR / f"ProfControl_backup_{datetime.now():%Y%m%d_%H%M%S}.db"
            target = filedialog.asksaveasfilename(
                parent=self, title="Salvar backup do Prof.Control",
                initialdir=str(BACKUP_DIR), initialfile=suggested.name,
                defaultextension=".db", filetypes=[("Banco SQLite", "*.db"), ("Todos os arquivos", "*.*")]
            )
            if not target:
                return
            dest = sqlite3.connect(target)
            try:
                self.db.conn.backup(dest)
            finally:
                dest.close()
            self.show_notice("Backup concluído", f"Cópia salva em:\\n{target}", parent=self)

        def restore_backup():
            from tkinter import filedialog
            source = filedialog.askopenfilename(
                parent=self, title="Selecionar backup para restaurar",
                filetypes=[("Banco SQLite", "*.db"), ("Todos os arquivos", "*.*")]
            )
            if not source:
                return
            if Path(source).resolve() == DB_PATH.resolve():
                self.show_notice("Arquivo inválido", "Selecione um backup diferente do banco em uso.", parent=self)
                return
            try:
                test = sqlite3.connect(f"file:{Path(source).resolve().as_posix()}?mode=ro", uri=True)
                check = test.execute("PRAGMA quick_check").fetchone()[0]
                tables = {r[0] for r in test.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                test.close()
                required = {"classes", "students", "activities", "grades", "closed_bimesters"}
                if check != "ok" or not required.issubset(tables):
                    raise ValueError("O arquivo não parece ser um backup válido do Prof.Control.")
            except Exception as exc:
                self.show_notice("Não foi possível restaurar", str(exc), parent=self)
                return
            if not self.confirm_action("Confirmar restauração",
                    "A restauração substituirá os dados atuais. Será criado um backup automático do estado atual. Continuar?",
                    parent=self, confirm_text="Restaurar dados", danger=True):
                return
            try:
                self.db.automatic_backup()
                source_conn = sqlite3.connect(source)
                try:
                    source_conn.backup(self.db.conn)
                finally:
                    source_conn.close()
                self.db.conn.commit()
                self.show_notice("Restauração concluída",
                    "Os dados foram restaurados. O programa será atualizado agora.", parent=self)
                self.show_home()
            except Exception as exc:
                self.show_notice("Erro na restauração", str(exc), parent=self)

        ctk.CTkButton(self.content, text="Criar backup agora", height=48,
                      command=make_backup).pack(anchor="w", pady=8)
        ctk.CTkLabel(self.content, text="Restaurar uma cópia anterior",
                     font=ctk.CTkFont(size=20, weight="bold")).pack(anchor="w", pady=(24, 4))
        ctk.CTkLabel(self.content, text="Escolha um arquivo .db criado anteriormente pelo Prof.Control.",
                     text_color="gray65").pack(anchor="w", pady=(0, 8))
        ctk.CTkButton(self.content, text="Selecionar backup e restaurar", height=48,
                      fg_color="#8A5A32", hover_color="#704726",
                      command=restore_backup).pack(anchor="w", pady=8)
        ctk.CTkLabel(self.content, text=f"Backups automáticos ficam em: {BACKUP_DIR}",
                     text_color="gray65", wraplength=900).pack(anchor="w", pady=(24, 0))

    def clear_content(self):
        for child in self.content.winfo_children():
            child.destroy()

    def heading(self, title, subtitle=None):
        ctk.CTkLabel(self.content, text=title, font=ctk.CTkFont(size=31, weight="bold")).pack(anchor="w", pady=(0, 4))
        if subtitle:
            ctk.CTkLabel(self.content, text=subtitle, text_color="gray65").pack(anchor="w", pady=(0, 18))

    def make_tree(self, parent, columns, headings):
        frame = ctk.CTkFrame(parent)
        frame.pack(fill="both", expand=True, pady=10)
        style = ttk.Style()
        style.configure("Treeview", rowheight=46, font=("Droid Sans", 15))
        style.configure("Treeview.Heading", font=("Droid Sans", 15, "bold"))
        tree = ttk.Treeview(frame, columns=columns, show="headings", height=14)
        for col, title in zip(columns, headings):
            tree.heading(col, text=title)
            tree.column(col, width=150, anchor="center")
        scroll = ttk.Scrollbar(frame, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=scroll.set)
        tree.pack(side="left", fill="both", expand=True, padx=(8, 0), pady=8)
        scroll.pack(side="right", fill="y", padx=(0, 8), pady=8)
        return tree

    def show_home(self):
        self.clear_content()
        self.heading("Painel inicial", "Visão geral do seu controle de notas.")
        classes = self.db.all("SELECT id, name, school_year FROM classes ORDER BY name")
        students = self.db.all("SELECT COUNT(*) FROM students")[0][0]
        cards = ctk.CTkFrame(self.content, fg_color="transparent")
        cards.pack(fill="x", pady=12)
        for title, value in [("Turmas cadastradas", len(classes)), ("Alunos cadastrados", students), ("Bimestres", "4")]:
            card = ctk.CTkFrame(cards, corner_radius=12)
            card.pack(side="left", fill="x", expand=True, padx=(0, 12))
            ctk.CTkLabel(card, text=title, text_color="gray65").pack(anchor="w", padx=18, pady=(16, 4))
            ctk.CTkLabel(card, text=str(value), font=ctk.CTkFont(size=30, weight="bold")).pack(anchor="w", padx=18, pady=(0, 16))
        self.render_year_end_action(self.content)
        ctk.CTkLabel(self.content, text="Turmas recentes", font=ctk.CTkFont(size=18, weight="bold")).pack(anchor="w", pady=(20, 8))
        tree = self.make_tree(self.content, ("name", "year", "count"), ("Turma", "Ano letivo", "Alunos"))
        for cid, name, year in classes:
            count = self.db.all("SELECT COUNT(*) FROM students WHERE class_id=?", (cid,))[0][0]
            tree.insert("", "end", iid=str(cid), values=(name, year or "—", count))

    def show_classes(self):
        """Tela única de gerenciamento: seleciona uma turma para abrir sua lista de alunos."""
        self.clear_content()
        self.heading("Turmas", "Crie uma turma ou abra uma existente para gerenciar seus alunos.")
        bar = ctk.CTkFrame(self.content, fg_color="transparent")
        bar.pack(fill="x")
        ctk.CTkButton(bar, text="+ Criar turma", height=42, command=self.add_class).pack(side="left")
        ctk.CTkButton(bar, text="Abrir turma", height=42, command=self.open_selected_class).pack(side="left", padx=8)
        ctk.CTkButton(bar, text="Editar turma", height=42, command=self.edit_class).pack(side="left", padx=8)
        ctk.CTkButton(bar, text="Excluir turma", height=42, fg_color="#9b3030", hover_color="#7d2424",
                      command=self.delete_class).pack(side="left", padx=8)
        self.class_tree = self.make_tree(
            self.content, ("name", "subject", "year", "students"),
            ("Turma", "Matéria", "Ano letivo", "Quantidade de alunos")
        )
        for cid, name, subject, year in self.db.all("SELECT id, name, subject, school_year FROM classes ORDER BY name"):
            count = self.db.all("SELECT COUNT(*) FROM students WHERE class_id=?", (cid,))[0][0]
            self.class_tree.insert("", "end", iid=str(cid), values=(name, subject or "—", year or "—", count))
        self.class_tree.bind("<Double-1>", lambda _event: self.open_selected_class())

    def open_selected_class(self):
        selected = self.class_tree.selection() if hasattr(self, "class_tree") else ()
        if not selected:
            self.show_notice("Turmas", "Selecione uma turma para abrir.")
            return
        self.render_students(int(selected[0]))

    def class_form(self, title, values=None, class_id=None):
        values = values or ("", "", "")
        dialog = ctk.CTkToplevel(self)
        dialog.title(title)
        dialog.geometry("560x430")
        dialog.minsize(560, 430)
        dialog.transient(self)
        dialog.resizable(False, False)
        ctk.CTkLabel(dialog, text=title, font=ctk.CTkFont(size=23, weight="bold"),
                     text_color="#17243A").pack(pady=(24, 16))
        form = ctk.CTkFrame(dialog, fg_color="transparent")
        form.pack(fill="both", expand=True, padx=36)
        fields = []
        for label, value, hint in [
            ("Nome da turma", values[0], "Ex.: 9º B"),
            ("Ano letivo", values[1] or "", "Ex.: 2026"),
            ("Matéria", values[2] or "", "Ex.: História")
        ]:
            ctk.CTkLabel(form, text=label, font=ctk.CTkFont(size=16, weight="bold")).pack(anchor="w", pady=(8, 4))
            entry = ctk.CTkEntry(form, height=42, placeholder_text=hint, font=ctk.CTkFont(size=15))
            entry.pack(fill="x", pady=(0, 6))
            if value:
                entry.insert(0, value)
            fields.append(entry)
        actions = ctk.CTkFrame(dialog, fg_color="transparent")
        actions.pack(fill="x", padx=36, pady=(8, 24))
        def save():
            name, year, subject = [field.get().strip() for field in fields]
            if not name:
                self.show_notice("Campo obrigatório", "Informe o nome da turma.", parent=dialog)
                fields[0].focus_set()
                return
            if class_id is None:
                new_class_id = self.db.run("INSERT INTO classes(name, school_year, subject) VALUES(?,?,?)",
                                           (name, year, subject))
            else:
                self.db.run("UPDATE classes SET name=?, school_year=?, subject=? WHERE id=?",
                            (name, year, subject, class_id))
                new_class_id = class_id
            dialog.destroy()
            if class_id is None:
                # Após criar, abre a turma para que a lista de chamada possa ser importada imediatamente.
                self.render_students(new_class_id)
            else:
                self.show_classes()
        ctk.CTkButton(actions, text="Cancelar", height=44, fg_color="#64748B",
                      hover_color="#475569", command=dialog.destroy).pack(side="left", expand=True, fill="x", padx=(0, 8))
        ctk.CTkButton(actions, text="Salvar turma", height=44, font=ctk.CTkFont(size=15, weight="bold"),
                      command=save).pack(side="left", expand=True, fill="x", padx=(8, 0))
        dialog.protocol("WM_DELETE_WINDOW", dialog.destroy)
        self.center_dialog(dialog, self)
        dialog.grab_set()
        dialog.wait_window()

    def add_class(self):
        self.class_form("Nova turma")

    def edit_class(self):
        selected = self.class_tree.selection()
        if not selected:
            self.show_notice("Turmas", "Selecione uma turma primeiro.")
            return
        cid = int(selected[0])
        row = self.db.all("SELECT name, school_year, subject FROM classes WHERE id=?", (cid,))[0]
        self.class_form("Editar turma", row, cid)

    def delete_class(self):
        selected = self.class_tree.selection()
        if not selected:
            self.show_notice("Turmas", "Selecione uma turma primeiro."); return
        if self.confirm_action("Excluir turma", "Excluir a turma e todos os seus alunos, atividades e notas? Esta ação não pode ser desfeita.", confirm_text="Excluir turma", danger=True):
            self.db.run("DELETE FROM classes WHERE id=?", (int(selected[0]),))
            self.show_classes()

    def class_options(self):
        return self.db.all("SELECT id, name FROM classes ORDER BY name")

    def choose_class(self, parent, callback):
        classes = self.class_options()
        if not classes:
            self.show_notice("Atenção", "Cadastre uma turma primeiro."); return
        dialog = ctk.CTkToplevel(self)
        dialog.title("Selecionar turma"); dialog.geometry("340x170"); dialog.transient(self); dialog.grab_set()
        ctk.CTkLabel(dialog, text="Selecione a turma").pack(pady=(20, 8))
        options = {name: cid for cid, name in classes}
        choice = ctk.StringVar(value=classes[0][1])
        ctk.CTkOptionMenu(dialog, values=list(options), variable=choice).pack(pady=8)
        def confirm():
            cid = options[choice.get()]
            dialog.destroy(); callback(cid)
        ctk.CTkButton(dialog, text="Continuar", command=confirm).pack(pady=12)

    def show_students(self):
        """Compatibilidade com chamadas antigas: a gestão de alunos agora fica dentro de Turmas."""
        self.show_classes()

    def render_students(self, class_id):
        self.current_class_id = class_id
        self.clear_content()
        row = self.db.all("SELECT name FROM classes WHERE id=?", (class_id,))
        if not row:
            self.show_classes()
            return
        name = row[0][0]
        self.heading(f"Turmas  /  {name}", "Gerencie os alunos desta turma e importe sua lista de chamada.")
        bar = ctk.CTkFrame(self.content, fg_color="transparent")
        bar.pack(fill="x")
        ctk.CTkButton(bar, text="← Voltar às turmas", height=42, fg_color="#64748B",
                      hover_color="#475569", command=self.show_classes).pack(side="left", padx=(0, 8))
        ctk.CTkButton(bar, text="+ Adicionar aluno", height=42,
                      command=lambda: self.add_student(class_id)).pack(side="left", padx=8)
        ctk.CTkButton(bar, text="Importar lista da chamada", height=42,
                      command=lambda: self.import_students(class_id)).pack(side="left", padx=8)
        ctk.CTkButton(bar, text="Editar nome", height=42,
                      command=lambda: self.edit_student(class_id)).pack(side="left", padx=8)
        ctk.CTkButton(bar, text="Remover selecionado", height=42, fg_color="#9b3030",
                      hover_color="#7d2424", command=lambda: self.delete_student(class_id)).pack(side="left", padx=8)
        student_count = self.db.all("SELECT COUNT(*) FROM students WHERE class_id=?", (class_id,))[0][0]
        if student_count == 0:
            ctk.CTkLabel(
                self.content,
                text="Esta turma ainda não possui alunos. Use “Importar lista da chamada” para cadastrar a turma rapidamente.",
                text_color="#287A4B", font=ctk.CTkFont(size=14, weight="bold"),
                wraplength=950, justify="left"
            ).pack(anchor="w", pady=(10, 0))
        style = ttk.Style()
        style.configure("Student.Treeview", rowheight=48, font=("Droid Sans", 16))
        style.configure("Student.Treeview.Heading", font=("Droid Sans", 16, "bold"))
        frame = ctk.CTkFrame(self.content)
        frame.pack(fill="both", expand=True, pady=10)
        self.student_tree = ttk.Treeview(frame, columns=("name", "observation"), show="headings",
                                         style="Student.Treeview", height=14)
        self.student_tree.heading("name", text="Nome do aluno")
        self.student_tree.heading("observation", text="Observação")
        self.student_tree.column("name", width=300, anchor="w")
        self.student_tree.column("observation", width=650, anchor="w")
        sy = ttk.Scrollbar(frame, orient="vertical", command=self.student_tree.yview)
        self.student_tree.configure(yscrollcommand=sy.set)
        self.student_tree.pack(side="left", fill="both", expand=True, padx=(8, 0), pady=8)
        sy.pack(side="right", fill="y", padx=(0, 8), pady=8)
        self.student_tree.column("name", width=220, anchor="w")
        self.student_tree.column("observation", width=500, anchor="w")
        for sid, student, observation in self.db.all(
            "SELECT id, name, observation FROM students WHERE class_id=? ORDER BY name", (class_id,)
        ):
            self.student_tree.insert("", "end", iid=str(sid), values=(student, observation or ""))
        obs_panel = ctk.CTkFrame(self.content)
        obs_panel.pack(fill="x", pady=(0, 10))
        ctk.CTkLabel(obs_panel, text="Observação individual do aluno selecionado",
                     font=ctk.CTkFont(weight="bold")).pack(anchor="w", padx=12, pady=(8, 2))
        self.student_observation = ctk.CTkTextbox(obs_panel, height=65)
        self.student_observation.pack(fill="x", padx=12, pady=5)
        self.student_observation.insert(
            "1.0", "Selecione um aluno para escrever uma observação que ficará associada ao cadastro dele."
        )
        self.student_observation.configure(state="disabled")
        self.student_observation_id = None

        def load_observation(_event=None):
            selected = self.student_tree.selection()
            if not selected:
                return
            self.student_observation_id = int(selected[0])
            note = self.db.all("SELECT observation FROM students WHERE id=?", (self.student_observation_id,))[0][0] or ""
            self.student_observation.configure(state="normal")
            self.student_observation.delete("1.0", "end")
            self.student_observation.insert("1.0", note)

        self.student_tree.bind("<<TreeviewSelect>>", load_observation)
        ctk.CTkButton(obs_panel, text="Salvar observação", command=self.save_student_observation).pack(
            anchor="e", padx=12, pady=(0, 8)
        )

    def save_student_observation(self):
        sid = getattr(self, "student_observation_id", None)
        if sid is None:
            self.show_notice("Observação", "Selecione um aluno primeiro."); return
        note = self.student_observation.get("1.0", "end-1c").strip()
        self.db.run("UPDATE students SET observation=? WHERE id=?", (note, sid))
        self.show_notice("Observação", "Observação salva com sucesso.")
        self.render_students(self.current_class_id)

    def import_students(self, class_id):
        """Recebe texto copiado da chamada, filtra status/códigos e mostra prévia."""
        dialog = ctk.CTkToplevel(self)
        dialog.title("Importar alunos da chamada")
        dialog.geometry("780x650")
        dialog.minsize(650, 520)
        dialog.transient(self)
        dialog.grab_set()
        ctk.CTkLabel(dialog, text="Cole aqui a lista copiada da chamada", font=ctk.CTkFont(size=21, weight="bold")).pack(anchor="w", padx=18, pady=(18, 4))
        ctk.CTkLabel(dialog, text="O sistema tentará identificar os nomes e ignorar matrícula, códigos e status como ALUNO ATIVO / ALUNO INATIVO.", wraplength=720, justify="left", text_color="gray65", font=ctk.CTkFont(size=14)).pack(anchor="w", padx=18, pady=(0, 10))
        source = ctk.CTkTextbox(dialog, height=230, font=ctk.CTkFont(size=14))
        source.pack(fill="both", expand=True, padx=18, pady=6)
        preview_label = ctk.CTkLabel(dialog, text="Prévia dos nomes identificados", font=ctk.CTkFont(size=17, weight="bold"))
        preview_label.pack(anchor="w", padx=18, pady=(10, 2))
        preview = ctk.CTkTextbox(dialog, height=170, font=ctk.CTkFont(size=14))
        preview.pack(fill="both", expand=True, padx=18, pady=6)
        parsed_names = []

        def make_preview():
            nonlocal parsed_names
            parsed_names = self.extract_student_names(source.get("1.0", "end-1c"))
            existing = {r[0].strip().casefold() for r in self.db.all("SELECT name FROM students WHERE class_id=?", (class_id,))}
            unique, seen = [], set()
            duplicates = 0
            for name in parsed_names:
                key = name.casefold()
                if key in seen or key in existing:
                    duplicates += 1
                    continue
                seen.add(key)
                unique.append(name)
            parsed_names = unique
            preview.configure(state="normal")
            preview.delete("1.0", "end")
            preview.insert("1.0", "\n".join(parsed_names) if parsed_names else "Nenhum nome foi identificado. Tente colar a lista em linhas ou colunas.")
            preview.configure(state="disabled")
            preview_label.configure(text=f"Prévia: {len(parsed_names)} novo(s) aluno(s) identificado(s) — {duplicates} duplicado(s) ignorado(s)")

        def confirm_import():
            if not parsed_names:
                make_preview()
            if not parsed_names:
                self.show_notice("Importação", "Não há nomes novos para importar.", parent=dialog)
                return
            if not self.confirm_action("Confirmar importação", f"Cadastrar {len(parsed_names)} aluno(s) nesta turma?", parent=dialog, confirm_text="Importar alunos"):
                return
            self.db.automatic_backup()
            self.db.conn.executemany("INSERT INTO students(class_id,name) VALUES(?,?)", [(class_id, n) for n in parsed_names])
            self.db.conn.commit()
            count = len(parsed_names)
            dialog.destroy()
            self.render_students(class_id)
            self.show_notice("Importação concluída", f"{count} aluno(s) cadastrado(s).", parent=self)

        buttons = ctk.CTkFrame(dialog, fg_color="transparent")
        buttons.pack(fill="x", padx=18, pady=12)
        ctk.CTkButton(buttons, text="Identificar nomes / gerar prévia", height=42, font=ctk.CTkFont(size=14), command=make_preview).pack(side="left")
        ctk.CTkButton(buttons, text="Importar alunos", height=42, font=ctk.CTkFont(size=14), command=confirm_import).pack(side="right")

    @staticmethod
    def extract_student_names(raw_text):
        """Heurística conservadora para listas tabulares de chamada.

        Aceita um nome por linha ou linhas com colunas separadas por TAB, | ou ;.
        Remove status e campos administrativos; ignora cabeçalhos e linhas sem nome.
        """
        import re
        status_words = {"ATIVO", "INATIVO", "ALUNO", "ALUNA", "ATIVA", "INATIVA", "MATRICULADO", "CANCELADO", "TRANSFERIDO", "DESISTENTE", "LICENCA", "LICENÇA", "MEDICA", "MÉDICA", "MEDICO", "MÉDICO", "ATESTADO", "FALTOSO", "FALTOSA", "AFASTADO", "AFASTADA", "TRANCADO", "TRANCADA"}
        header_words = {"NOME", "NOME DO ALUNO", "ALUNO", "ALUNOS", "MATRICULA", "MATRÍCULA", "RA", "STATUS", "SITUACAO", "SITUAÇÃO"}
        results = []
        for line in raw_text.replace("\r", "\n").splitlines():
            line = line.strip()
            if not line:
                continue
            # Se houver colunas, analisa cada campo isoladamente para não incorporar status/códigos.
            fields = [x.strip() for x in re.split(r"\t+|\s{2,}|[;|]", line) if x.strip()]
            if len(fields) == 1:
                candidate = fields[0]
                # Remove numeração ou matrícula no começo da linha.
                candidate = re.sub(r"^\s*(?:\d{4,}[-./ ]*)+", "", candidate)
                # Remove status administrativos no fim da linha.
                candidate = re.sub(r"\s+(?:ALUNO\s+)?(?:IN)?ATIV[OA]S?\s*$", "", candidate, flags=re.I)
                candidate = re.sub(r"\s+(?:MATR[IÍ]CULA|RA|C[IÍ]DIGO)\s*[:#-]?\s*\w+\s*$", "", candidate, flags=re.I)
            else:
                # Campos com cara de nome têm letras e ao menos duas palavras; status/cabeçalho não entram.
                candidates = []
                for field in fields:
                    cleaned = re.sub(r"^\s*(?:\d{4,}[-./ ]*)+", "", field).strip(" -:#")
                    normalized = re.sub(r"[^A-ZÀ-Ü]", " ", cleaned.upper())
                    words = normalized.split()
                    if not words or cleaned.upper() in header_words:
                        continue
                    if any(w in status_words for w in words) and len(words) <= 3:
                        continue
                    if re.fullmatch(r"[\d./_-]+", cleaned):
                        continue
                    if len(words) >= 2 and len(cleaned) >= 5:
                        candidates.append(cleaned)
                if not candidates:
                    continue
                # Em exportações comuns, o nome costuma ser o primeiro campo textual com nome completo.
                candidate = candidates[0]
            candidate = re.sub(r"\s+", " ", candidate).strip(" -;|\t")
            if not candidate:
                continue
            normalized = re.sub(r"[^A-ZÀ-Ü]", " ", candidate.upper())
            words = normalized.split()
            if candidate.upper() in header_words or not words:
                continue
            if any(w in status_words for w in words):
                continue
            if len(words) < 2 or len(candidate) < 5:
                continue
            if re.search(r"\b(?:ATIVO|INATIVO|MATR[IÍ]CULA|STATUS|SITUAÇÃO)\b", candidate, re.I):
                continue
            if candidate.casefold() not in {x.casefold() for x in results}:
                results.append(candidate)
        return results

    def add_student(self, class_id):
        name = simpledialog.askstring("Adicionar aluno", "Nome completo do aluno:", parent=self)
        if name and name.strip():
            self.db.run("INSERT INTO students(class_id, name) VALUES(?,?)", (class_id, name.strip()))
            self.render_students(class_id)

    def edit_student(self, class_id):
        selected = self.student_tree.selection()
        if not selected:
            self.show_notice("Alunos", "Selecione um aluno primeiro."); return
        sid = int(selected[0])
        current = self.db.all("SELECT name FROM students WHERE id=?", (sid,))[0][0]
        name = simpledialog.askstring("Editar aluno", "Nome completo:", initialvalue=current, parent=self)
        if name and name.strip():
            self.db.run("UPDATE students SET name=? WHERE id=?", (name.strip(), sid))
            self.render_students(class_id)

    def delete_student(self, class_id):
        selected = self.student_tree.selection()
        if not selected:
            self.show_notice("Alunos", "Selecione um aluno primeiro."); return
        if self.confirm_action("Excluir aluno", "Excluir este aluno e seus lançamentos de notas? Esta ação não pode ser desfeita.", confirm_text="Excluir aluno", danger=True):
            self.db.run("DELETE FROM students WHERE id=?", (int(selected[0]),))
            self.render_students(class_id)

    def show_grades(self):
        self.clear_content()
        self.heading("Lançamento de notas", "Escolha uma turma para registrar atividades e consultar médias.")
        self.choose_class(self.content, self.render_grades)

    def render_grades(self, class_id, selected_bimester=None):
        # Ao entrar pela lista de turmas, abre o bimestre com registros
        # que recebeu a interação mais recente. Chamadas internas que passam
        # um bimestre explícito continuam respeitando a seleção solicitada.
        if selected_bimester is None:
            selected_bimester = self.db.latest_recorded_bimester(class_id)
        self.current_class_id = class_id
        self.clear_content()
        class_name = self.db.all("SELECT name FROM classes WHERE id=?", (class_id,))[0][0]
        self.heading(f"Notas — {class_name}", "Cadastre atividades e lance notas por aluno.")
        top = ctk.CTkFrame(self.content, fg_color="transparent"); top.pack(fill="x")
        ctk.CTkLabel(top, text="Bimestre:").pack(side="left", padx=(0, 8))
        bim = ctk.CTkOptionMenu(top, values=["1", "2", "3", "4"], command=lambda v: (self.update_bimester_status(class_id, int(v)), self.refresh_grade_table(class_id, int(v))))
        bim.set(str(selected_bimester)); bim.pack(side="left")
        self.add_activity_button = ctk.CTkButton(top, text="+ Nova atividade", command=lambda: self.add_activity(class_id, int(bim.get())))
        self.add_activity_button.pack(side="left", padx=12)
        self.move_bimester_button = ctk.CTkButton(top, text="Alterar bimestre das notas",
            command=lambda: self.change_grades_bimester(class_id, int(bim.get())))
        self.move_bimester_button.pack(side="left", padx=6)
        self.close_button = ctk.CTkButton(top, text="Fechar bimestre", fg_color="#287a4b", hover_color="#1f603a", command=lambda: self.close_bimester(class_id, int(bim.get())))
        self.close_button.pack(side="right")
        self.bimester_status = ctk.CTkLabel(self.content, text="")
        self.bimester_status.pack(anchor="w", pady=(6,0))
        self.update_bimester_status(class_id, selected_bimester)
        self.grade_table_frame = ctk.CTkFrame(self.content); self.grade_table_frame.pack(fill="both", expand=True, pady=12)
        self.refresh_grade_table(class_id, selected_bimester)

    def update_bimester_status(self, class_id, bimester):
        closed = self.db.is_bimester_closed(class_id, bimester)
        if closed:
            self.bimester_status.configure(text="BIMESTRE FECHADO — notas e atividades bloqueadas. Consulte o registro em 'Bimestres fechados'.", text_color="#d69e36")
            self.add_activity_button.configure(state="disabled")
            self.close_button.configure(state="disabled", text="Bimestre fechado")
        else:
            self.bimester_status.configure(text="Bimestre em andamento — lançamentos liberados.", text_color="gray65")
            self.add_activity_button.configure(state="normal")
            self.close_button.configure(state="normal", text="Fechar bimestre")

    def add_activity(self, class_id, bimester):
        self.open_activity_editor(class_id, bimester)

    def change_grades_bimester(self, class_id, source_bimester):
        """Corrige o bimestre de todas as atividades e notas sem relançamentos."""
        if self.db.is_bimester_closed(class_id, source_bimester):
            self.show_notice("Bimestre fechado", "Reabra o bimestre antes de alterar sua identificação.", parent=self)
            return
        dialog = ctk.CTkToplevel(self)
        dialog.title("Alterar bimestre das notas")
        dialog.geometry("480x250")
        dialog.transient(self)
        ctk.CTkLabel(dialog, text=f"Notas atualmente no {source_bimester}º bimestre",
                     font=ctk.CTkFont(size=18, weight="bold")).pack(pady=(22, 10))
        ctk.CTkLabel(dialog, text="Selecione o bimestre correto:").pack(pady=4)
        target = tk.StringVar(value=str(source_bimester))
        ctk.CTkOptionMenu(dialog, values=["1", "2", "3", "4"], variable=target, width=120).pack(pady=8)
        def apply():
            destination = int(target.get())
            if destination == source_bimester:
                dialog.destroy()
                return
            if not self.confirm_action("Confirmar alteração",
                    f"Todas as atividades e notas do {source_bimester}º bimestre serão transferidas para o {destination}º bimestre. "
                    "Notas, pesos, vistos e observações serão mantidos. Deseja continuar?",
                    parent=dialog, confirm_text="Alterar bimestre"):
                return
            try:
                count = self.db.move_activities_to_bimester(class_id, source_bimester, destination)
                dialog.destroy()
                self.render_grades(class_id, destination)
                self.show_notice("Bimestre atualizado",
                    f"{count} atividade(s) e todos os lançamentos associados foram transferidos para o {destination}º bimestre.", parent=self)
            except (ValueError, sqlite3.IntegrityError) as exc:
                self.show_notice("Não foi possível alterar", str(exc), parent=dialog)
        ctk.CTkButton(dialog, text="Confirmar alteração", command=apply, height=40).pack(pady=14)
        self.center_dialog(dialog, self)
        dialog.grab_set()

    def edit_activity(self, class_id, bimester, activities):
        if not activities:
            self.show_notice("Atividades", "Não há atividades para editar.")
            return
        labels = {f"{a[1]} (peso {a[3]:g})": a for a in activities}
        picker = ctk.CTkToplevel(self)
        picker.title("Selecionar atividade")
        picker.geometry("520x210")
        picker.transient(self); picker.grab_set()
        ctk.CTkLabel(picker, text="Escolha a atividade que deseja editar", font=ctk.CTkFont(size=18, weight="bold")).pack(pady=(22, 10))
        choice = tk.StringVar(value=next(iter(labels)))
        ctk.CTkOptionMenu(picker, values=list(labels), variable=choice, width=400, height=40, font=ctk.CTkFont(size=15)).pack(pady=8)
        def proceed():
            activity = labels[choice.get()]
            picker.destroy()
            self.open_activity_editor(class_id, bimester, activity)
        actions = ctk.CTkFrame(picker, fg_color="transparent")
        actions.pack(pady=14)
        ctk.CTkButton(actions, text="Editar atividade", height=42, font=ctk.CTkFont(size=15), command=proceed).pack(side="left", padx=6)
        ctk.CTkButton(actions, text="Excluir atividade", height=42, font=ctk.CTkFont(size=15), fg_color="#9b3030", hover_color="#7d2424", command=lambda: self.delete_activity(class_id, bimester, labels[choice.get()], picker)).pack(side="left", padx=6)

    def delete_activity(self, class_id, bimester, activity, picker=None):
        """Exclui uma atividade da turma e seus lançamentos após confirmação explícita."""
        if self.db.is_bimester_closed(class_id, bimester):
            self.show_notice("Bimestre fechado", "Este bimestre está fechado e não aceita exclusões.", parent=picker or self)
            return
        aid, activity_name = activity[0], activity[1]
        grade_count = self.db.all("SELECT COUNT(*) FROM grades WHERE activity_id=?", (aid,))[0][0]
        detail = (f"A atividade '{activity_name}' possui {grade_count} lançamento(s). " if grade_count else "")
        warning = detail + "Excluir a atividade também apagará todos os lançamentos associados a ela. Essa ação não pode ser desfeita. Deseja continuar?"
        if not self.confirm_action("Confirmar exclusão", warning, parent=picker or self, confirm_text="Excluir atividade", danger=True):
            return
        self.db.run("DELETE FROM activities WHERE id=?", (aid,))
        if picker is not None and picker.winfo_exists():
            picker.destroy()
        self.refresh_grade_table(class_id, bimester)
        self.show_notice("Atividade excluída", f"'{activity_name}' foi excluída com seus lançamentos.", parent=self)

    def open_activity_editor(self, class_id, bimester, activity=None):
        if self.db.is_bimester_closed(class_id, bimester):
            self.show_notice("Bimestre fechado", "Este bimestre está fechado e não aceita alterações.")
            return
        editing = activity is not None
        title = "Editar atividade" if editing else "Nova atividade"
        dialog = ctk.CTkToplevel(self); dialog.title(title); dialog.geometry("480x500"); dialog.transient(self); dialog.grab_set()
        ctk.CTkLabel(dialog, text=title, font=ctk.CTkFont(size=22, weight="bold")).pack(pady=(18, 8))
        ctk.CTkLabel(dialog, text="Nome da atividade", font=ctk.CTkFont(size=15)).pack(pady=(8, 3))
        name = ctk.CTkEntry(dialog, width=380, height=42, font=ctk.CTkFont(size=16), placeholder_text="Ex.: Trabalho sobre Roma")
        name.pack(pady=4)
        ctk.CTkLabel(dialog, text="Tipo", font=ctk.CTkFont(size=15)).pack(pady=(10, 3))
        kind = tk.StringVar(value=activity[2] if editing else "regular")
        kind_menu = ctk.CTkOptionMenu(dialog, values=["regular", "visto"], variable=kind, height=38, font=ctk.CTkFont(size=15))
        kind_menu.pack(pady=4)
        ctk.CTkLabel(dialog, text="Peso na média", font=ctk.CTkFont(size=15)).pack(pady=(10, 3))
        weight = ctk.CTkEntry(dialog, width=180, height=40, font=ctk.CTkFont(size=16)); weight.pack(pady=4)
        ctk.CTkLabel(dialog, text="Total de vistos possíveis (para atividade do tipo visto)", font=ctk.CTkFont(size=14)).pack(pady=(10, 3))
        max_seen = ctk.CTkEntry(dialog, width=180, height=40, font=ctk.CTkFont(size=16)); max_seen.pack(pady=4)
        if editing:
            aid, old_name, old_kind, old_weight, old_max = activity
            name.insert(0, old_name); weight.insert(0, str(old_weight)); max_seen.insert(0, str(old_max or 10))
        else:
            aid = None; weight.insert(0, "1"); max_seen.insert(0, "10")
        def toggle_vistos(*_):
            max_seen.configure(state="normal" if kind.get() == "visto" else "disabled")
        kind_menu.configure(command=lambda _v: toggle_vistos())
        toggle_vistos()
        def save():
            try:
                activity_name = name.get().strip()
                w = float(weight.get().replace(",", "."))
                total = int(max_seen.get()) if kind.get() == "visto" else None
                if not activity_name or w <= 0 or (kind.get() == "visto" and total <= 0):
                    raise ValueError
                if editing:
                    existing_grades = self.db.all("SELECT COUNT(*), MAX(vistos) FROM grades WHERE activity_id=?", (aid,))[0]
                    if kind.get() != activity[2] and existing_grades[0] > 0:
                        raise ValueError("Não é possível trocar o tipo de uma atividade que já possui lançamentos. Crie outra atividade para usar outro tipo.")
                    self.db.run("UPDATE activities SET name=?,kind=?,weight=?,max_vistos=? WHERE id=?", (activity_name, kind.get(), w, total, aid))
                    if kind.get() == "visto":
                        self.db.run("UPDATE grades SET vistos=MIN(vistos, ?) WHERE activity_id=? AND vistos IS NOT NULL", (total, aid))
                else:
                    self.db.run("INSERT INTO activities(class_id,bimester,name,kind,weight,max_vistos) VALUES(?,?,?,?,?,?)", (class_id,bimester,activity_name,kind.get(),w,total))
                dialog.destroy(); self.refresh_grade_table(class_id,bimester)
            except sqlite3.IntegrityError:
                self.show_notice("Erro", "Já existe uma atividade com esse nome neste bimestre.", parent=dialog)
            except (ValueError, TypeError) as exc:
                self.show_notice("Dados inválidos", str(exc) or "Confira o nome, o peso e o total de vistos.", parent=dialog)
        ctk.CTkButton(dialog, text="Salvar alterações" if editing else "Salvar atividade", height=44, font=ctk.CTkFont(size=16, weight="bold"), command=save).pack(pady=18)

    def refresh_grade_table(self, class_id, bimester):
        # Preserva a posição da lista, o aluno selecionado e o texto da busca
        # antes de reconstruir a tabela após um lançamento.
        previous_state = {"y": 0.0, "selection": (), "search": ""}
        old_tree = getattr(self, "grade_tree", None)
        if old_tree is not None:
            try:
                view = old_tree.yview()
                if view:
                    previous_state["y"] = view[0]
                previous_state["selection"] = old_tree.selection()
                old_search = getattr(self, "grade_search_entry", None)
                if old_search is not None and old_search.winfo_exists():
                    previous_state["search"] = old_search.get()
            except tk.TclError:
                pass
        for child in self.grade_table_frame.winfo_children(): child.destroy()
        activities = self.db.all("SELECT id,name,kind,weight,max_vistos FROM activities WHERE class_id=? AND bimester=? ORDER BY id", (class_id,bimester))
        students = self.db.all("SELECT id,name FROM students WHERE class_id=? ORDER BY name COLLATE NOCASE", (class_id,))
        toolbar = ctk.CTkFrame(self.grade_table_frame, fg_color="transparent")
        toolbar.pack(fill="x", padx=10, pady=(8, 2))
        ctk.CTkLabel(toolbar, text="Pesquisar aluno:", font=ctk.CTkFont(size=16, weight="bold")).pack(side="left", padx=(0,8))
        search = ctk.CTkEntry(toolbar, width=300, height=40, font=ctk.CTkFont(size=16), placeholder_text="Digite o nome do aluno...")
        search.pack(side="left")
        if previous_state["search"]:
            search.insert(0, previous_state["search"])
        if not activities:
            ctk.CTkLabel(self.grade_table_frame, text="Nenhuma atividade cadastrada neste bimestre. Clique em '+ Nova atividade' para começar.", font=ctk.CTkFont(size=17), wraplength=850).pack(padx=20,pady=35)
            return
        columns = ("student", "observation") + tuple(f"a{a[0]}" for a in activities) + ("average",)
        wrap = ctk.CTkFrame(self.grade_table_frame, fg_color="transparent"); wrap.pack(fill="both",expand=True,padx=8,pady=8)
        style = ttk.Style()
        style.configure("Grade.Treeview", rowheight=66, font=("Droid Sans", 16))
        style.configure("Grade.Treeview.Heading", font=("Droid Sans", 15, "bold"))
        tree = ttk.Treeview(wrap, columns=columns, show="headings", style="Grade.Treeview")
        tree.heading("student", text="Aluno"); tree.column("student", width=260, minwidth=210, anchor="w", stretch=True)
        tree.heading("observation", text="Observação"); tree.column("observation", width=300, minwidth=180, anchor="w", stretch=True)
        for aid, aname, kind, weight, max_vistos in activities:
            tree.heading(f"a{aid}", text=f"{aname}\nPeso {weight:g}")
            tree.column(f"a{aid}", width=145, minwidth=110, anchor="center", stretch=True)
        tree.heading("average", text="Média"); tree.column("average", width=115, minwidth=100, anchor="center", stretch=False)
        yscroll=ttk.Scrollbar(wrap,orient="vertical",command=tree.yview); xscroll=ttk.Scrollbar(wrap,orient="horizontal",command=tree.xview)
        tree.configure(yscrollcommand=yscroll.set,xscrollcommand=xscroll.set)
        tree.grid(row=0,column=0,sticky="nsew"); yscroll.grid(row=0,column=1,sticky="ns"); xscroll.grid(row=1,column=0,sticky="ew")
        self.grade_tree = tree
        self.grade_search_entry = search
        wrap.grid_rowconfigure(0,weight=1); wrap.grid_columnconfigure(0,weight=1)
        for sid, sname in students:
            vals=[]
            for aid, aname, kind, weight, max_vistos in activities:
                rec=self.db.all("SELECT score,vistos FROM grades WHERE activity_id=? AND student_id=?",(aid,sid))
                if not rec or (rec[0][0] is None and rec[0][1] is None):
                    value = f"0/{max_vistos}" if kind == "visto" and max_vistos else ("0" if kind == "regular" else "—")
                elif kind == 'visto':
                    value = f"{rec[0][1] or 0}/{max_vistos}"
                else:
                    value = f"{(rec[0][0] if rec[0][0] is not None else 0):.1f}"
                vals.append(value)
            avg=self.db.average(sid,class_id,bimester)
            observation = self.db.all("SELECT observation FROM students WHERE id=?", (sid,))[0][0] or ""
            rounded = self.db.rounded_average(avg)
            vals=[sname, observation]+vals+[str(rounded) if rounded is not None else "—"]
            tree.insert("","end",iid=str(sid),values=vals)
        # Mantém todos os IDs, inclusive os temporariamente ocultos pela pesquisa.
        all_student_items = [str(sid) for sid, _name in students]
        def filter_students(*_):
            term = search.get().strip().casefold()
            for item in all_student_items:
                if not tree.exists(item):
                    continue
                student_name = str(tree.item(item, "values")[0]).casefold()
                if term in student_name:
                    tree.reattach(item, "", "end")
                else:
                    tree.detach(item)
        search.bind("<KeyRelease>", filter_students)
        # Restaura a pesquisa, a rolagem vertical e a seleção após atualizar notas.
        if previous_state["search"]:
            filter_students()
        def restore_table_position():
            try:
                if not tree.winfo_exists():
                    return
                tree.yview_moveto(previous_state["y"])
                selected = [sid for sid in previous_state["selection"] if tree.exists(sid)]
                if selected:
                    tree.selection_set(selected)
                    tree.focus(selected[0])
            except tk.TclError:
                pass
        self.after_idle(restore_table_position)
        controls=ctk.CTkFrame(self.grade_table_frame,fg_color="transparent"); controls.pack(fill="x",padx=10,pady=(0,6))
        ctk.CTkLabel(controls,text="Duplo clique em uma nota para editar. Enter ou Tab confirma. Use F11 para tela cheia.",text_color="gray65", font=ctk.CTkFont(size=14)).pack(side="left")
        ctk.CTkButton(controls,text="Gerenciar atividades",font=ctk.CTkFont(size=15),height=42,command=lambda:self.edit_activity(class_id,bimester,activities)).pack(side="right", padx=(8,0))
        ctk.CTkButton(controls,text="Lançar / editar por formulário",font=ctk.CTkFont(size=15),height=42,command=lambda:self.edit_grade(tree,activities,class_id,bimester)).pack(side="right")
        activity_by_column = {f"#{i+3}": a for i, a in enumerate(activities)}
        tree.bind("<Double-1>", lambda event: self.begin_cell_edit(event, tree, activity_by_column, class_id, bimester))
        tree.bind("<Double-1>", lambda event: self.begin_observation_edit(event, tree, class_id), add="+")
        ctk.CTkLabel(self.grade_table_frame, text="Dê duplo clique na coluna Observação para editar o texto ao lado do nome do aluno.", text_color="gray65", font=ctk.CTkFont(size=13)).pack(anchor="w", padx=12, pady=(0,6))

    def begin_observation_edit(self, event, tree, class_id):
        if tree.identify("region", event.x, event.y) != "cell" or tree.identify_column(event.x) != "#2":
            return
        row = tree.identify_row(event.y)
        if not row:
            return
        bbox = tree.bbox(row, "#2")
        if not bbox:
            return
        x, y, width, height = bbox
        editor = ttk.Entry(tree, font=("Droid Sans", 13))
        editor.place(x=x, y=y, width=width, height=height)
        editor.insert(0, tree.set(row, "observation"))
        editor.select_range(0, "end")
        editor.focus_set()
        done = {"value": False}
        def commit(_event=None):
            if done["value"]:
                return "break"
            note = editor.get().strip()
            self.db.run("UPDATE students SET observation=? WHERE id=?", (note, int(row)))
            tree.set(row, "observation", note)
            done["value"] = True
            editor.destroy()
            return "break"
        def cancel(_event=None):
            done["value"] = True
            editor.destroy()
            return "break"
        editor.bind("<Return>", commit)
        editor.bind("<KP_Enter>", commit)
        editor.bind("<FocusOut>", commit)
        editor.bind("<Escape>", cancel)
        return "break"

    def close_bimester(self, class_id, bimester):
        class_row = self.db.all("SELECT name, school_year, subject FROM classes WHERE id=?", (class_id,))
        if not class_row: return
        class_name, school_year, subject = class_row[0]
        professor = self.db.all("SELECT value FROM app_settings WHERE key='professor_name'")
        professor_name = professor[0][0] if professor else ""
        if self.db.is_bimester_closed(class_id, bimester):
            self.show_notice("Bimestre já fechado", "Este bimestre já possui um registro fechado."); return
        if not self.confirm_action("Fechar bimestre", f"Deseja fechar o {bimester}º bimestre da turma {class_name}?\n\nSerá criado um registro permanente para consulta. Os fechamentos anteriores continuarão disponíveis no histórico.", confirm_text="Fechar bimestre"):
            return
        activities = self.db.all("SELECT id,name,kind,weight,max_vistos FROM activities WHERE class_id=? AND bimester=? ORDER BY id", (class_id,bimester))
        students = self.db.all("SELECT id,name,observation FROM students WHERE class_id=? ORDER BY name", (class_id,))
        activity_data = []
        for aid, aname, kind, weight, max_vistos in activities:
            activity_data.append({"id": aid, "name": aname, "kind": kind, "weight": weight, "max_vistos": max_vistos})
        student_data = []
        for sid, sname, observation in students:
            grades = {}
            for aid, *_ in activities:
                row = self.db.all("SELECT score,vistos FROM grades WHERE activity_id=? AND student_id=?", (aid,sid))
                if row:
                    grades[str(aid)] = {"score": row[0][0], "vistos": row[0][1]}
            avg = self.db.average(sid, class_id, bimester)
            rounded_avg = self.db.rounded_average(avg)
            student_data.append({"id": sid, "name": sname, "observation": observation or "", "grades": grades, "average": rounded_avg})
        snapshot = {
            "metadata": {"professor_name": professor_name or "Não informado", "subject": subject or "Não informada"},
            "activities": activity_data,
            "students": student_data
        }
        self.db.run("INSERT INTO closed_bimesters(class_id,class_name,bimester,school_year,closed_at,snapshot) VALUES(?,?,?,?,?,?)", (class_id,class_name,bimester,school_year or "",datetime.now().strftime("%d/%m/%Y %H:%M"),json.dumps(snapshot,ensure_ascii=False)))
        self.db.run("DELETE FROM reopened_bimesters WHERE class_id=? AND bimester=?", (class_id, bimester))
        self.show_notice("Bimestre fechado", "Novo registro salvo. Os fechamentos anteriores continuam preservados no histórico.")
        self.show_closed_bimesters()

    def show_closed_bimesters(self):
        self.clear_content()
        self.heading("Bimestres fechados", "Consulte os registros anteriores ou restaure um bimestre para continuar os lançamentos.")
        self.render_year_end_action(self.content)
        records = self.db.all("SELECT id,class_name,bimester,school_year,closed_at FROM closed_bimesters ORDER BY id DESC")
        tree = self.make_tree(self.content, ("class", "bimester", "year", "date"), ("Turma", "Bimestre", "Ano letivo", "Fechado em"))
        for rid, cname, bim, year, closed in records:
            tree.insert("", "end", iid=str(rid), values=(cname, f"{bim}º", year or "—", closed))
        bar = ctk.CTkFrame(self.content, fg_color="transparent")
        bar.pack(fill="x", pady=8)
        ctk.CTkButton(bar, text="Consultar registro", command=lambda:self.view_closed_record(tree)).pack(side="left")
        ctk.CTkButton(bar, text="▤  PDF / Imprimir", command=lambda:self.print_selected_closed_record(tree)).pack(side="left", padx=8)
        ctk.CTkButton(bar, text="Restaurar turma", fg_color="#287a4b", hover_color="#1f603a", command=lambda:self.restore_closed_bimester(tree)).pack(side="left", padx=8)
        ctk.CTkButton(bar, text="Excluir registro selecionado", fg_color="#9b3030", hover_color="#7d2424", command=lambda:self.delete_closed_record(tree)).pack(side="left", padx=8)

    def restore_closed_bimester(self, tree):
        selected = tree.selection()
        if not selected:
            self.show_notice("Restaurar bimestre", "Selecione um registro de fechamento primeiro.")
            return
        row = self.db.all("SELECT class_id,bimester,class_name FROM closed_bimesters WHERE id=?", (int(selected[0]),))
        if not row:
            return
        class_id, bimester, class_name = row[0]
        if not self.confirm_action("Restaurar turma", f"Deseja reabrir o {bimester}º bimestre da turma {class_name}?\\n\\nAs notas, atividades e vistos atuais serão mantidos. O registro histórico não será apagado.", confirm_text="Restaurar turma"):
            return
        self.db.run("INSERT INTO reopened_bimesters(class_id,bimester,reopened_at) VALUES(?,?,?) "
                    "ON CONFLICT(class_id,bimester) DO UPDATE SET reopened_at=excluded.reopened_at",
                    (class_id, bimester, datetime.now().strftime("%d/%m/%Y %H:%M")))
        self.render_grades(class_id, bimester)

    def view_closed_record(self, tree):
        selected = tree.selection()
        if not selected:
            self.show_notice("Consulta", "Selecione um fechamento."); return
        row = self.db.all("SELECT class_name,bimester,school_year,closed_at,snapshot FROM closed_bimesters WHERE id=?", (int(selected[0]),))
        if not row: return
        cname,bim,year,closed,snapshot_text = row[0]
        snapshot = json.loads(snapshot_text)
        dialog = ctk.CTkToplevel(self); dialog.title(f"Consulta — {cname} — {bim}º bimestre"); dialog.geometry("950x580"); dialog.transient(self)
        ctk.CTkLabel(dialog, text=f"{cname} | {bim}º bimestre | {year or 'Ano não informado'}", font=ctk.CTkFont(size=20,weight="bold")).pack(anchor="w", padx=16, pady=(16,4))
        metadata = snapshot.get("metadata", {})
        ctk.CTkLabel(dialog, text=f"Professor: {metadata.get('professor_name') or 'Não informado'}  |  Matéria: {metadata.get('subject') or 'Não informada'}", text_color="gray65").pack(anchor="w", padx=16, pady=(0,4))
        ctk.CTkLabel(dialog, text=f"Registro fechado em {closed} — consulta somente leitura", text_color="gray65").pack(anchor="w", padx=16, pady=(0,10))
        frame=ctk.CTkFrame(dialog); frame.pack(fill="both",expand=True,padx=12,pady=8)
        cols=("student",)+tuple(f"a{i}" for i,_ in enumerate(snapshot["activities"]))+("average",)
        treeview=ttk.Treeview(frame,columns=cols,show="headings")
        treeview.heading("student",text="Aluno"); treeview.column("student",width=190,anchor="w")
        for i,a in enumerate(snapshot["activities"]):
            key=f"a{i}"; treeview.heading(key,text=f"{a['name']} (peso {a['weight']:g})"); treeview.column(key,width=120,anchor="center")
        treeview.heading("average",text="Nota final"); treeview.column("average",width=100,anchor="center")
        treeview.tag_configure("below", background="#F8D7DA", foreground="#842029")
        treeview.tag_configure("passed", background="#D1E7DD", foreground="#0F5132")
        for student in snapshot["students"]:
            values=[student["name"]]
            for a in snapshot["activities"]:
                grade=student["grades"].get(str(a["id"]))
                if not grade: value="—"
                elif a["kind"]=="visto": value=f"{grade['vistos']}/{a['max_vistos']}" if grade['vistos'] is not None else "—"
                else: value=f"{grade['score']:.1f}" if grade['score'] is not None else "—"
                values.append(value)
            final_grade = student["average"]
            final_integer = int(Decimal(str(final_grade)).quantize(Decimal("1"), rounding=ROUND_HALF_UP)) if final_grade is not None else None
            values.append(str(final_integer) if final_integer is not None else "—")
            tag = "below" if final_integer is not None and final_integer < 5 else "passed" if final_integer is not None else ""
            treeview.insert("","end",values=values,tags=(tag,) if tag else ())
        treeview.pack(fill="both",expand=True,padx=8,pady=8)
        footer = ctk.CTkFrame(dialog, fg_color="transparent")
        footer.pack(fill="x", padx=16, pady=(0,12))
        ctk.CTkLabel(footer,text="Vermelho: nota abaixo de 5  •  Verde: nota 5 ou mais",text_color="gray65").pack(side="left")
        ctk.CTkButton(footer, text="▤  Gerar PDF / Imprimir", height=40, font=ctk.CTkFont(size=15, weight="bold"),
                      command=lambda: self.export_closed_pdf(cname,bim,year,closed,snapshot)).pack(side="right")

    def print_selected_closed_record(self, tree):
        selected = tree.selection()
        if not selected:
            self.show_notice("PDF / Impressão", "Selecione um bimestre fechado primeiro.")
            return
        row = self.db.all("SELECT class_name,bimester,school_year,closed_at,snapshot FROM closed_bimesters WHERE id=?", (int(selected[0]),))
        if row:
            cname,bim,year,closed,snapshot_text = row[0]
            self.export_closed_pdf(cname,bim,year,closed,json.loads(snapshot_text))

    def export_closed_pdf(self, class_name, bimester, school_year, closed_at, snapshot):
        """Gera uma lista A4 limpa: aluno, nota final e observação; abre o PDF para impressão."""
        try:
            from reportlab.lib import colors
            from reportlab.lib.enums import TA_CENTER, TA_LEFT
            from reportlab.lib.pagesizes import A4
            from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
            from reportlab.lib.units import mm
            from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer, KeepTogether
            from xml.sax.saxutils import escape
        except ImportError:
            self.show_notice("Biblioteca ausente", "Para gerar PDF, instale as dependências com:\npy -m pip install -r requirements.txt")
            return

        default_name = f"Notas_{class_name.replace(' ', '_')}_{bimester}bimestre.pdf"
        output = filedialog.asksaveasfilename(parent=self, title="Salvar lista de notas em PDF", initialfile=default_name,
                                               defaultextension=".pdf", filetypes=[("Arquivo PDF", "*.pdf")])
        if not output:
            return
        styles = getSampleStyleSheet()
        title_style = ParagraphStyle("ProfTitle", parent=styles["Title"], fontName="Helvetica-Bold", fontSize=16, leading=20,
                                     textColor=colors.HexColor("#17243A"), alignment=TA_LEFT, spaceAfter=3)
        sub_style = ParagraphStyle("ProfSub", parent=styles["Normal"], fontSize=9, leading=12,
                                   textColor=colors.HexColor("#566579"), spaceAfter=2)
        cell_style = ParagraphStyle("Cell", parent=styles["Normal"], fontSize=9, leading=12, wordWrap="CJK")
        name_style = ParagraphStyle("NameCell", parent=cell_style, fontName="Helvetica-Bold")
        metadata = snapshot.get("metadata", {})
        professor_name = metadata.get("professor_name") or "Não informado"
        subject = metadata.get("subject") or "Não informada"
        story = [Paragraph("Prof.Control — Lista de notas finais", title_style),
                 Paragraph(f"Turma: {escape(str(class_name))}    |    Matéria: {escape(str(subject))}", sub_style),
                 Paragraph(f"Professor responsável: {escape(str(professor_name))}", sub_style),
                 Paragraph(f"{int(bimester)}º bimestre    |    Ano letivo: {escape(str(school_year or '—'))}", sub_style),
                 Paragraph(f"Registro fechado em: {escape(str(closed_at))}", sub_style), Spacer(1, 7*mm)]
        data = [[Paragraph("ALUNO", name_style), Paragraph("OBSERVAÇÃO", name_style), Paragraph("NOTA FINAL", name_style)]]
        for student in snapshot.get("students", []):
            final_grade = student.get("average")
            grade_text = "—" if final_grade is None else str(int(Decimal(str(final_grade)).quantize(Decimal("1"), rounding=ROUND_HALF_UP)))
            observation = escape(str(student.get("observation") or "")).replace("\n", "<br/>")
            data.append([Paragraph(escape(str(student.get("name", ""))), name_style),
                         Paragraph(observation if observation else "—", cell_style),
                         Paragraph(grade_text, ParagraphStyle("Grade", parent=name_style, alignment=TA_CENTER, fontSize=11))])
        table = Table(data, colWidths=[64*mm, 91*mm, 25*mm], repeatRows=1, hAlign="LEFT")
        table.setStyle(TableStyle([
            ("BACKGROUND", (0,0), (-1,0), colors.HexColor("#E8EEF5")),
            ("TEXTCOLOR", (0,0), (-1,0), colors.HexColor("#17243A")),
            ("GRID", (0,0), (-1,-1), 0.45, colors.HexColor("#C8D1DC")),
            ("VALIGN", (0,0), (-1,-1), "MIDDLE"),
            ("ALIGN", (2,1), (2,-1), "CENTER"),
            ("LEFTPADDING", (0,0), (-1,-1), 7), ("RIGHTPADDING", (0,0), (-1,-1), 7),
            ("TOPPADDING", (0,0), (-1,-1), 7), ("BOTTOMPADDING", (0,0), (-1,-1), 7),
            ("ROWBACKGROUNDS", (0,1), (-1,-1), [colors.white, colors.HexColor("#F7F9FC")]),
        ]))
        story.append(table)
        doc = SimpleDocTemplate(output, pagesize=A4, rightMargin=15*mm, leftMargin=15*mm, topMargin=14*mm, bottomMargin=15*mm,
                                title=f"Notas finais - {class_name} - {bimester}º bimestre", author="Prof.Control")
        doc.build(story)
        try:
            if sys.platform.startswith("win"):
                os.startfile(output)
            elif sys.platform == "darwin":
                subprocess.Popen(["open", output])
            else:
                subprocess.Popen(["xdg-open", output])
            self.show_notice("PDF pronto", f"Lista criada com sucesso:\n{output}\n\nO PDF foi aberto para você conferir e imprimir.")
        except Exception as exc:
            self.show_notice("PDF pronto", f"Arquivo salvo em:\n{output}\n\nNão foi possível abrir automaticamente: {exc}")

    def delete_closed_record(self, tree):
        selected = tree.selection()
        if not selected:
            self.show_notice("Registros", "Selecione um registro primeiro."); return
        if self.confirm_action("Excluir fechamento", "Excluir permanentemente este registro histórico? As notas atuais da turma não serão alteradas.", confirm_text="Excluir registro", danger=True):
            self.db.run("DELETE FROM closed_bimesters WHERE id=?", (int(selected[0]),))
            self.show_closed_bimesters()

    def begin_cell_edit(self, event, tree, activity_by_column, class_id, bimester):
        """Abre um Entry sobre a célula da atividade clicada para edição inline."""
        region = tree.identify("region", event.x, event.y)
        column = tree.identify_column(event.x)
        row = tree.identify_row(event.y)
        if region != "cell" or not row or column not in activity_by_column:
            return
        if self.db.is_bimester_closed(class_id, bimester):
            return
        activity = activity_by_column[column]
        aid, _name, kind, _weight, max_vistos = activity
        bbox = tree.bbox(row, column)
        if not bbox:
            return
        x, y, width, height = bbox
        current = tree.set(row, tree["columns"][int(column[1:])-1])
        if current == "—":
            current = ""
        elif kind == "visto" and "/" in current:
            current = current.split("/", 1)[0]
        editor = ttk.Entry(tree, font=("Droid Sans", 13))
        editor.place(x=x, y=y, width=width, height=height)
        editor.insert(0, current)
        editor.select_range(0, "end")
        editor.focus_set()
        finished = {"value": False}

        def commit(_event=None):
            if finished["value"]:
                return "break"
            raw = editor.get().strip().replace(",", ".")
            try:
                if raw == "":
                    self.db.run("DELETE FROM grades WHERE activity_id=? AND student_id=?", (aid, int(row)))
                elif kind == "visto":
                    number = int(raw)
                    if number < 0:
                        raise ValueError
                    number = min(number, int(max_vistos))
                    self.db.run("INSERT INTO grades(activity_id,student_id,vistos) VALUES(?,?,?) ON CONFLICT(activity_id,student_id) DO UPDATE SET vistos=excluded.vistos,score=NULL", (aid, int(row), number))
                else:
                    number = float(raw)
                    if number < 0 or number > 10:
                        raise ValueError
                    self.db.run("INSERT INTO grades(activity_id,student_id,score) VALUES(?,?,?) ON CONFLICT(activity_id,student_id) DO UPDATE SET score=excluded.score,vistos=NULL", (aid, int(row), number))
                finished["value"] = True
                # Atualiza somente as células afetadas. Não recria o Treeview:
                # reconstruí-lo fazia a barra de rolagem saltar para o início.
                if raw == "":
                    cell_value = "—"
                elif kind == "visto":
                    cell_value = f"{number}/{max_vistos}"
                else:
                    cell_value = f"{number:.1f}"
                try:
                    tree.set(row, tree["columns"][int(column[1:]) - 1], cell_value)
                    average = self.db.average(int(row), class_id, bimester)
                    rounded_average = self.db.rounded_average(average)
                    tree.set(row, "average", str(rounded_average) if rounded_average is not None else "—")
                    tree.selection_set(row)
                    tree.focus(row)
                    tree.focus_set()
                except tk.TclError:
                    pass
                editor.destroy()
            except (ValueError, TypeError):
                finished["value"] = True
                editor.destroy()
                self.show_notice("Valor inválido", "Digite uma nota entre 0 e 10 ou uma quantidade inteira de vistos dentro do total permitido.", parent=self)
            return "break"

        def cancel(_event=None):
            if not finished["value"]:
                finished["value"] = True
                editor.destroy()
            return "break"

        editor.bind("<Return>", commit)
        editor.bind("<KP_Enter>", commit)
        editor.bind("<FocusOut>", commit)
        editor.bind("<Escape>", cancel)
        editor.bind("<Tab>", commit)

    def edit_grade(self, tree, activities, class_id, bimester):
        if self.db.is_bimester_closed(class_id, bimester):
            self.show_notice("Bimestre fechado", "Este bimestre está fechado. Consulte o registro histórico para visualizar as notas."); return
        selected=tree.selection()
        if not selected:
            self.show_notice("Lançamento","Selecione um aluno na tabela."); return
        sid=int(selected[0]); student_name=tree.item(selected[0],"values")[0]
        dialog=ctk.CTkToplevel(self); dialog.title("Lançar nota"); dialog.geometry("480x390"); dialog.transient(self); dialog.grab_set()
        ctk.CTkLabel(dialog,text=f"Aluno: {student_name}",font=ctk.CTkFont(size=19,weight="bold")).pack(pady=(18,8))
        labels={f"{a[1]} (peso {a[3]:g})":a for a in activities}
        choice=ctk.StringVar(value=list(labels)[0])
        ctk.CTkLabel(dialog,text="Atividade").pack(pady=(8,3))
        ctk.CTkOptionMenu(dialog,values=list(labels),variable=choice).pack(pady=4)
        ctk.CTkLabel(dialog,text="Nota de 0 a 10 ou quantidade de vistos").pack(pady=(12,3))
        value=ctk.CTkEntry(dialog,width=160,placeholder_text="Ex.: 8,5 ou 12"); value.pack(pady=4)
        def save():
            activity=labels[choice.get()]
            try:
                raw=value.get().strip().replace(",", ".")
                if not raw: raise ValueError
                if activity[2]=='visto':
                    n=int(raw)
                    if n<0: raise ValueError
                    n=min(n,int(activity[4]))
                    self.db.run("INSERT INTO grades(activity_id,student_id,vistos) VALUES(?,?,?) ON CONFLICT(activity_id,student_id) DO UPDATE SET vistos=excluded.vistos,score=NULL",(activity[0],sid,n))
                else:
                    n=float(raw)
                    if n<0 or n>10: raise ValueError
                    self.db.run("INSERT INTO grades(activity_id,student_id,score) VALUES(?,?,?) ON CONFLICT(activity_id,student_id) DO UPDATE SET score=excluded.score,vistos=NULL",(activity[0],sid,n))
                dialog.destroy(); self.refresh_grade_table(class_id,bimester)
            except ValueError:
                value.delete(0, "end")
                self.show_notice("Valor inválido", "Informe uma nota entre 0 e 10 ou uma quantidade de vistos dentro do total permitido.",parent=dialog)
                if dialog.winfo_exists():
                    value.focus_set()
        ctk.CTkButton(dialog,text="Salvar lançamento",command=save).pack(pady=18)

if __name__ == "__main__":
    app = App()
    app.mainloop()
