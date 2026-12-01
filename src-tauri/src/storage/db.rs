use std::fs;
use std::path::{Path, PathBuf};
use std::sync::Mutex;

use rusqlite::{params, Connection};

use crate::error::StudioResult;
use crate::models::{BrandKitRecord, ProjectRecord, StorageStats};

pub struct StudioDb {
    conn: Mutex<Connection>,
    pub data_dir: PathBuf,
    pub temp_dir: PathBuf,
    pub default_output_dir: PathBuf,
}

impl StudioDb {
    pub fn open_default() -> StudioResult<Self> {
        let base = dirs::data_local_dir()
            .unwrap_or_else(|| PathBuf::from("."))
            .join("LarcClipperPro");
        Self::open_at(base)
    }

    pub fn open_at(data_dir: PathBuf) -> StudioResult<Self> {
        let temp_dir = data_dir.join("temp");
        let default_output_dir = dirs::video_dir()
            .unwrap_or_else(|| data_dir.join("exports"))
            .join("LarcClipper Pro");

        fs::create_dir_all(&data_dir)?;
        fs::create_dir_all(&temp_dir)?;
        fs::create_dir_all(&default_output_dir)?;

        let db_path = data_dir.join("studio.db");
        let conn = Connection::open(db_path)?;
        let db = Self {
            conn: Mutex::new(conn),
            data_dir,
            temp_dir,
            default_output_dir,
        };
        db.migrate()?;
        Ok(db)
    }

    #[cfg(test)]
    pub fn open_in_memory(temp_dir: PathBuf) -> StudioResult<Self> {
        fs::create_dir_all(&temp_dir)?;
        let conn = Connection::open_in_memory()?;
        let db = Self {
            conn: Mutex::new(conn),
            data_dir: temp_dir.parent().unwrap_or(&temp_dir).to_path_buf(),
            temp_dir: temp_dir.clone(),
            default_output_dir: temp_dir.join("exports"),
        };
        db.migrate()?;
        Ok(db)
    }

    fn migrate(&self) -> StudioResult<()> {
        let conn = self.conn.lock().expect("db lock poisoned");
        conn.execute_batch(
            r#"
            PRAGMA journal_mode = WAL;
            CREATE TABLE IF NOT EXISTS settings_kv (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS projects (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                channel TEXT NOT NULL,
                source TEXT NOT NULL,
                url TEXT NOT NULL,
                duration TEXT NOT NULL,
                clips_count INTEGER NOT NULL DEFAULT 0,
                rendered_count INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS brand_kits (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                is_default INTEGER NOT NULL DEFAULT 0,
                payload_json TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS calendar_posts (
                id TEXT PRIMARY KEY,
                clip_id TEXT NOT NULL,
                day INTEGER NOT NULL,
                time TEXT NOT NULL,
                title TEXT NOT NULL,
                platform TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'scheduled'
            );
            "#,
        )?;
        Ok(())
    }

    pub fn set_setting(&self, key: &str, value: &str) -> StudioResult<()> {
        let conn = self.conn.lock().expect("db lock poisoned");
        conn.execute(
            "INSERT INTO settings_kv (key, value) VALUES (?1, ?2)
             ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            params![key, value],
        )?;
        Ok(())
    }

    pub fn get_setting(&self, key: &str) -> StudioResult<Option<String>> {
        let conn = self.conn.lock().expect("db lock poisoned");
        let mut stmt = conn.prepare("SELECT value FROM settings_kv WHERE key = ?1")?;
        let mut rows = stmt.query(params![key])?;
        if let Some(row) = rows.next()? {
            Ok(Some(row.get(0)?))
        } else {
            Ok(None)
        }
    }

    pub fn upsert_project(&self, p: &ProjectRecord) -> StudioResult<()> {
        let conn = self.conn.lock().expect("db lock poisoned");
        conn.execute(
            "INSERT INTO projects (id, title, channel, source, url, duration, clips_count, rendered_count, created_at)
             VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8, ?9)
             ON CONFLICT(id) DO UPDATE SET
               title = excluded.title,
               clips_count = excluded.clips_count,
               rendered_count = excluded.rendered_count",
            params![
                p.id,
                p.title,
                p.channel,
                p.source,
                p.url,
                p.duration,
                p.clips_count,
                p.rendered_count,
                p.created_at
            ],
        )?;
        Ok(())
    }

    pub fn list_projects(&self) -> StudioResult<Vec<ProjectRecord>> {
        let conn = self.conn.lock().expect("db lock poisoned");
        let mut stmt = conn.prepare(
            "SELECT id, title, channel, source, url, duration, clips_count, rendered_count, created_at
             FROM projects ORDER BY created_at DESC",
        )?;
        let rows = stmt.query_map([], |row| {
            Ok(ProjectRecord {
                id: row.get(0)?,
                title: row.get(1)?,
                channel: row.get(2)?,
                source: row.get(3)?,
                url: row.get(4)?,
                duration: row.get(5)?,
                clips_count: row.get(6)?,
                rendered_count: row.get(7)?,
                created_at: row.get(8)?,
            })
        })?;
        let mut out = Vec::new();
        for item in rows {
            out.push(item?);
        }
        Ok(out)
    }

    pub fn upsert_brand_kit(&self, kit: &BrandKitRecord) -> StudioResult<()> {
        let conn = self.conn.lock().expect("db lock poisoned");
        if kit.is_default {
            conn.execute("UPDATE brand_kits SET is_default = 0", [])?;
        }
        conn.execute(
            "INSERT INTO brand_kits (id, name, is_default, payload_json)
             VALUES (?1, ?2, ?3, ?4)
             ON CONFLICT(id) DO UPDATE SET
               name = excluded.name,
               is_default = excluded.is_default,
               payload_json = excluded.payload_json",
            params![kit.id, kit.name, kit.is_default as i32, kit.payload_json],
        )?;
        Ok(())
    }

    pub fn list_brand_kits(&self) -> StudioResult<Vec<BrandKitRecord>> {
        let conn = self.conn.lock().expect("db lock poisoned");
        let mut stmt = conn.prepare(
            "SELECT id, name, is_default, payload_json FROM brand_kits ORDER BY is_default DESC, name ASC",
        )?;
        let rows = stmt.query_map([], |row| {
            let def_int: i32 = row.get(2)?;
            Ok(BrandKitRecord {
                id: row.get(0)?,
                name: row.get(1)?,
                is_default: def_int != 0,
                payload_json: row.get(3)?,
            })
        })?;
        let mut out = Vec::new();
        for item in rows {
            out.push(item?);
        }
        Ok(out)
    }

    pub fn delete_brand_kit(&self, id: &str) -> StudioResult<()> {
        let conn = self.conn.lock().expect("db lock poisoned");
        conn.execute("DELETE FROM brand_kits WHERE id = ?1", params![id])?;
        Ok(())
    }

    pub fn cookies_path(&self) -> PathBuf {
        self.data_dir.join("cookies.txt")
    }

    pub fn storage_stats(&self) -> StudioResult<StorageStats> {
        let bytes = dir_size_bytes(&self.temp_dir);
        Ok(StorageStats {
            data_dir: self.data_dir.to_string_lossy().into_owned(),
            temp_dir: self.temp_dir.to_string_lossy().into_owned(),
            output_dir: self.default_output_dir.to_string_lossy().into_owned(),
            temp_size_bytes: bytes,
            temp_size_mb: bytes / (1024 * 1024),
        })
    }

    /// Safely wipes ONLY files inside `temp_dir`. Never touches `cookies.txt`,
    /// `studio.db`, or exported final MP4 files.
    pub fn clear_temp_cache(&self) -> StudioResult<u64> {
        let freed = dir_size_bytes(&self.temp_dir);
        if self.temp_dir.exists() {
            for entry in fs::read_dir(&self.temp_dir)? {
                let entry = entry?;
                let path = entry.path();
                if path.is_dir() {
                    let _ = fs::remove_dir_all(&path);
                } else {
                    let _ = fs::remove_file(&path);
                }
            }
        }
        Ok(freed)
    }
}

fn dir_size_bytes(path: &Path) -> u64 {
    let mut total = 0u64;
    if let Ok(entries) = fs::read_dir(path) {
        for entry in entries.flatten() {
            let p = entry.path();
            if p.is_dir() {
                total += dir_size_bytes(&p);
            } else if let Ok(meta) = entry.metadata() {
                total += meta.len();
            }
        }
    }
    total
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn sqlite_persists_settings_projects_brand_kits_and_clears_only_temp() {
        let root = std::env::temp_dir().join(format!("larc_db_test_{}", uuid::Uuid::new_v4()));
        let temp_dir = root.join("temp");
        let db = StudioDb::open_in_memory(temp_dir.clone()).unwrap();

        db.set_setting("ai_model", "gemini-2.5-flash").unwrap();
        assert_eq!(db.get_setting("ai_model").unwrap().as_deref(), Some("gemini-2.5-flash"));

        let proj = ProjectRecord {
            id: "p1".into(),
            title: "Podcast Sore".into(),
            channel: "Ngobrol Santai".into(),
            source: "youtube".into(),
            url: "https://youtube.com/watch?v=abc".into(),
            duration: "1:42:15".into(),
            clips_count: 8,
            rendered_count: 5,
            created_at: "2026-11-28".into(),
        };
        db.upsert_project(&proj).unwrap();
        assert_eq!(db.list_projects().unwrap().len(), 1);

        let kit = BrandKitRecord {
            id: "bk1".into(),
            name: "Clean Viral".into(),
            is_default: true,
            payload_json: r#"{"ratio":"9:16"}"#.into(),
        };
        db.upsert_brand_kit(&kit).unwrap();
        assert_eq!(db.list_brand_kits().unwrap()[0].name, "Clean Viral");

        // Write a temp file and verify cookies outside temp remain untouched
        fs::write(temp_dir.join("proxy.mp4"), vec![0u8; 4096]).unwrap();
        let cookies = root.join("cookies.txt");
        fs::write(&cookies, "# Netscape HTTP Cookie File\n").unwrap();

        let freed = db.clear_temp_cache().unwrap();
        assert!(freed >= 4096);
        assert!(cookies.exists(), "cookies.txt must never be deleted by clear_temp_cache");

        let _ = fs::remove_dir_all(&root);
    }
}
