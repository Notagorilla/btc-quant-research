#!/usr/bin/env python3
"""Quick sanity check of what the collector has written so far.

Reads only Parquet footers (row counts + ts_local min/max statistics), never the
data itself, so it runs in seconds and in little memory even on days of data.

Usage:  python collector/check_data.py [DATA_DIR]
"""
import sys
from pathlib import Path

import pyarrow.parquet as pq

data_dir = Path(sys.argv[1] if len(sys.argv) > 1 else "data")

for kind_dir in sorted(data_dir.glob("*/*")):
    files = sorted(kind_dir.rglob("*.parquet"))
    if not files:
        continue
    rows, t_min, t_max, bad = 0, None, None, 0
    for f in files:
        try:
            md = pq.ParquetFile(f).metadata
        except Exception:
            bad += 1
            continue
        rows += md.num_rows
        col = md.schema.to_arrow_schema().get_field_index("ts_local")
        for rg in range(md.num_row_groups):
            st = md.row_group(rg).column(col).statistics
            if st is not None and st.has_min_max:
                t_min = st.min if t_min is None else min(t_min, st.min)
                t_max = st.max if t_max is None else max(t_max, st.max)
    span_h = (t_max - t_min) / 3.6e9 if t_min is not None else 0
    size_gb = sum(f.stat().st_size for f in files) / 1e9
    print(f"{kind_dir.parent.name}/{kind_dir.name}: {len(files):,} files, "
          f"{rows:,} rows, {size_gb:.2f} GB, span {span_h:.1f} h, "
          f"avg {rows / max(span_h * 3600, 1):.0f} msg/s"
          + (f", {bad} unreadable files" if bad else ""))
