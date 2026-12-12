import os
import re
import glob
import json
import zipfile
from pathlib import Path
import pandas as pd

PODCAST_KEYS = ("episode_name", "episode_show_name", "spotify_episode_uri")
AUDIOBOOK_KEYS = ("audiobook_title", "audiobook_uri")

KEEP_KEYS = (
    "ts",
    "ms_played",
    "master_metadata_track_name",
    "master_metadata_album_artist_name",
    "master_metadata_album_album_name",
    "platform",
    "spotify_track_uri",
)

TZ_THAI = "Asia/Bangkok"

_PAREN_KW = (
    r"feat\.|ft\.|featuring|with\s+|from\s+|original\s+soundtrack\s+from|"
    r"ver\.|version|tv\s*size|movie\s*ver|moviever|remix|sped\s*up|"
    r"acoustic\s+ver|live|memento\s*mori|solomon\s*ver|主題歌|挿入歌"
)


def clean_track_name(name):
    """ทำความสะอาดชื่อเพลงให้เหลือแค่ชื่อเพลงจริงๆ โดยตัดพวก เวอร์ชันอะไร ร้องร่วมกับใครออก"""
    if not name:
        return name
    s = str(name)
    # 1) ตัดส่วนเสริมหลัง ' - ' (เช่น '- TV size', '- 2011 Remaster', '- Instrumental')
    s = re.split(r"\s+-\s+", s)[0]
    # 2) ตัดวงเล็บที่มีคำบ่งชี้เวอร์ชัน / เพลงประกอบ / feat. / with
    s = re.sub(
        r"\s*[\(（][^\(（）\)]*(?:" + _PAREN_KW + r")[^\(（）\)]*[\)）]",
        "",
        s,
        flags=re.IGNORECASE,
    )
    s = re.sub(
        r"\s*\[[^\[\]]*(?:full\s+version|wands\s*第5期\s*ver\.)[^\[\]]*\]",
        "",
        s,
        flags=re.IGNORECASE,
    )
    s = re.sub(r"\s*～(?:Ballad|U-ka's Solo)\s+Version～", "", s, flags=re.IGNORECASE)
    # 3) ตัด feat. / ft. ท้ายชื่อเพลงที่ไม่อยู่ในวงเล็บ
    s = re.sub(r"\s+\b(?:feat\.|ft\.)\s*.*$", "", s, flags=re.IGNORECASE)
    return s.strip() or str(name).strip()


def normalize_platform(platform_str):
    """แปลงชื่อ platform ดิบของ Spotify ให้เป็น 7 หมวดมาตรฐาน"""
    if not platform_str:
        return "not_applicable"
    p = str(platform_str).strip().lower()
    if p in ("android", "ios", "windows", "osx", "linux", "web_player", "not_applicable"):
        return p
    if "android" in p:
        return "android"
    if "ios" in p or "iphone" in p or "ipad" in p:
        return "ios"
    if "windows" in p or "win32" in p:
        return "windows"
    if "osx" in p or "mac" in p:
        return "osx"
    if "linux" in p:
        return "linux"
    if "web" in p or "player" in p or "chrome" in p or "safari" in p or "firefox" in p or "edge" in p:
        return "web_player"
    return "not_applicable"


def _has_any(record, keys):
    """Return True if any of the keys has a value that is not None"""
    return any(record.get(k) is not None for k in keys)


def filter_records(records, min_ms):
    kept = []
    for r in records:
        if (r.get("ms_played") or 0) < min_ms:
            continue  # listened too briefly
        if _has_any(r, PODCAST_KEYS):
            continue  # podcast
        if _has_any(r, AUDIOBOOK_KEYS):
            continue  # audiobook
        if r.get("master_metadata_track_name") is None:
            continue  # no track name
        kept.append(r)
    return kept


def keep_needed_keys(records):
    result = []
    for r in records:
        new_record = {}
        for k in KEEP_KEYS:
            val = r.get(k)
            if k == "master_metadata_track_name" and val is not None:
                val = clean_track_name(val)
            elif k == "platform":
                val = normalize_platform(val)
            new_record[k] = val
        result.append(new_record)
    return result


def _to_minutes(hhmm):
    """'18:30' -> 1110 (นาทีนับจากเที่ยงคืน)"""
    h, m = str(hhmm).split(":")[:2]
    return int(h) * 60 + int(m)


def localize_sort_and_trim(records, start_dt=None, end_dt=None,
                           month=0, day=None, start_time=None, end_time=None,
                           ts_format="space"):
    """month: 0 = ทุกเดือน | day: None = ทุกวัน
    start_time/end_time: ช่วงเวลาในแต่ละวัน 'HH:MM' (ข้ามเที่ยงคืนได้ เช่น 22:00 -> 02:00)"""
    if not records:
        return []

    df = pd.DataFrame(records)

    # 1) UTC -> เวลาไทย
    df["ts"] = pd.to_datetime(df["ts"], utc=True, errors="coerce").dt.tz_convert(TZ_THAI)

    # 2) ทิ้งแถวที่เวลาเสีย แล้วเรียงเก่า -> ใหม่
    df = df.dropna(subset=["ts"]).sort_values("ts", kind="stable")

    # 3) ตัดนอกช่วงวันเวลา (เวลาไทย)
    if start_dt is not None:
        df = df[df["ts"] >= start_dt]
    if end_dt is not None:
        df = df[df["ts"] <= end_dt]

    # 4) กรองเดือน / วัน / ช่วงเวลาในแต่ละวัน
    if month:
        df = df[df["ts"].dt.month == int(month)]
    if day:
        df = df[df["ts"].dt.day == int(day)]
    if start_time or end_time:
        mins = df["ts"].dt.hour * 60 + df["ts"].dt.minute
        a = _to_minutes(start_time) if start_time else 0
        b = _to_minutes(end_time) if end_time else 24 * 60 - 1
        keep = (mins >= a) & (mins <= b) if a <= b else (mins >= a) | (mins <= b)
        df = df[keep]

    if df.empty:
        return []

    # 5) แปลงกลับเป็น list of dict
    if ts_format == "space":
        df["ts"] = df["ts"].map(lambda t: t.isoformat(sep=" "))
    else:
        df["ts"] = df["ts"].map(lambda t: t.isoformat())
    df = df.astype(object).where(df.notna(), None)
    return df.to_dict("records")


def _load_raw_from_source(source_path, settings):
    """อ่านไฟล์ประวัติ Audio จากโฟลเดอร์ หรือจากไฟล์ .zip ตามปีที่ตั้งค่าไว้"""
    all_time = bool(settings.get("all_time", True))
    y = settings.get("year")

    def in_range(filename):
        if all_time or not y:
            return True
        years = [int(x) for x in re.findall(r"\d{4}", os.path.basename(filename))]
        if not years:
            return True
        return int(y) in years or (min(years) <= int(y) <= max(years))

    p = Path(source_path)
    raw = []

    if p.is_file() and p.suffix.lower() == ".zip":
        with zipfile.ZipFile(p, "r") as zf:
            members = []
            for info in zf.infolist():
                if info.is_dir() or info.filename.startswith("__MACOSX/"):
                    continue
                base = os.path.basename(info.filename.replace("\\", "/"))
                if re.match(r"^(streaming_history_audio_.*|streaminghistory(_music)?_?\d*)\.json$", base, re.I):
                    if in_range(base):
                        members.append(info)
            members.sort(key=lambda m: os.path.basename(m.filename.replace("\\", "/")))
            for info in members:
                with zf.open(info) as f:
                    data = json.loads(f.read().decode("utf-8-sig"))
                    if isinstance(data, list):
                        raw.extend(data)
        return raw

    # กรณีเป็นโฟลเดอร์ (ค้นหาทั้งในโฟลเดอร์ตรงๆ และโฟลเดอร์ย่อย 1 ชั้นเผื่อเลือกโฟลเดอร์แม่)
    patterns = [
        os.path.join(str(p), "Streaming_History_Audio_*.json"),
        os.path.join(str(p), "*", "Streaming_History_Audio_*.json"),
        os.path.join(str(p), "StreamingHistory*.json"),
        os.path.join(str(p), "*", "StreamingHistory*.json"),
    ]
    found = []
    seen = set()
    for pat in patterns:
        for fpath in sorted(glob.glob(pat)):
            norm = os.path.normcase(os.path.abspath(fpath))
            base = os.path.basename(fpath)
            if "video" in base.lower() or "podcast" in base.lower():
                continue
            if norm not in seen:
                seen.add(norm)
                found.append(fpath)
        if found:
            break  # ถ้าเจอในชั้นแรกแล้วไม่ต้องลงชั้นลูกซ้ำ

    files = [f for f in sorted(found, key=lambda x: os.path.basename(x)) if in_range(f)]
    for fpath in files:
        with open(fpath, "r", encoding="utf-8-sig") as f:
            data = json.load(f)
            if isinstance(data, list):
                raw.extend(data)
    return raw


def step1_get_records(settings, RAW_DIR, out_path=None):
    # 1) กำหนดขอบเขตเวลาเริ่มต้น-สิ้นสุดของปี (กรณีไม่ได้เลือก all_time)
    start = end = None
    if not settings.get("all_time", True) and settings.get("year"):
        y = int(settings["year"])
        start = pd.Timestamp(year=y, month=1, day=1, tz=TZ_THAI)
        end = pd.Timestamp(year=y, month=12, day=31, hour=23, minute=59, second=59, tz=TZ_THAI)

    # 2) อ่านและ merge ทุกไฟล์ที่ตรงเงื่อนไข
    raw = _load_raw_from_source(RAW_DIR, settings)

    # 3) ตัดเพลงที่ฟังสั้นเกิน / Podcast / Audiobook แล้วเก็บเฉพาะ keys ที่ต้องการ + คลีนชื่อเพลง
    min_ms = settings.get("min_ms_played")
    if min_ms is None:
        min_ms = 30000
    filtered = filter_records(raw, min_ms=min_ms)
    slim = keep_needed_keys(filtered)

    # 4) แปลงเป็นเวลาไทย เรียงเก่า -> ใหม่ แล้วตัดตาม year / month / day / start_time / end_time
    records = localize_sort_and_trim(
        slim, start, end,
        month=settings.get("month") or 0,
        day=settings.get("day"),
        start_time=settings.get("start_time"),
        end_time=settings.get("end_time"),
    )

    # 5) บันทึกเป็นไฟล์ JSON (ถ้าระบุ out_path)
    if out_path:
        os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(records, f, ensure_ascii=False, indent=2)

    return records


def prepare_cleaned_data(settings, raw_dir=None, out_path=None):
    """ฟังก์ชันหลักของ Data Preparer: รับ settings และคืนค่า Python Dictionary ที่ทำความสะอาดแล้ว"""
    project_root = Path(__file__).resolve().parent.parent
    target_dir = raw_dir or settings.get("folder_path") or str(
        project_root / "my_spotify_data" / "Spotify Extended Streaming History"
    )
    records = step1_get_records(settings, target_dir)
    cleaned_dict = {
        "settings": settings,
        "total_cleaned_records": len(records),
        "records": records,
    }
    if out_path:
        os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(cleaned_dict, f, ensure_ascii=False, indent=2)
    return cleaned_dict


if __name__ == "__main__":
    base_dir = Path(__file__).resolve().parent.parent
    raw_dir = base_dir / "my_spotify_data" / "Spotify Extended Streaming History"
    settings_file = base_dir / "mockdata" / "01_data_preparing_mock" / "case_01_all_time" / "ui_filter_settings.json"
    if settings_file.exists():
        with open(settings_file, "r", encoding="utf-8") as f:
            sample_settings = json.load(f)
    else:
        sample_settings = {
            "folder_path": str(raw_dir),
            "all_time": True,
            "year": None,
            "month": 0,
            "day": None,
            "start_time": None,
            "end_time": None,
            "min_ms_played": 30000,
            "top_n_repeat": 10,
            "top_m_artists": 5,
        }
    result = prepare_cleaned_data(sample_settings, raw_dir=str(raw_dir))
    print(f"Cleaned records: {result['total_cleaned_records']}")
