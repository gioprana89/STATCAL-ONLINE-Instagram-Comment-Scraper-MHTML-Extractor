from __future__ import annotations

import re
from datetime import datetime
from io import BytesIO
from pathlib import Path
from typing import Any, Dict

import matplotlib.pyplot as plt
import pandas as pd
import streamlit as st
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from instagram_extractor import parse_instagram_mhtml, scrape_instagram_url

st.set_page_config(
    page_title="STATCAL ONLINE - Instagram Comment Scraper & MHTML Extractor",
    page_icon="📷",
    layout="wide",
)

APP_NAME = "STATCAL ONLINE"
APP_TITLE = "Instagram Comment Scraper & MHTML Extractor"
APP_UPDATED = "Last updated on July 26, 2026"
WEBSITE_URL = "https://statcal.com/"
LOGO_PATH = Path("logo_statcal.png")
BRAND_COLOR = "1F4E79"

st.markdown(
    """
    <style>
      .block-container {padding-top: 1.3rem; padding-bottom: 2.8rem;}
      .statcal-card {
        border: 1px solid #D9E2F3; border-radius: 12px; padding: 1rem 1.1rem;
        background: #F8FBFF; margin-bottom: 0.9rem;
      }
      .small-note {font-size: 0.88rem; color: #4D5B6A;}
    </style>
    """,
    unsafe_allow_html=True,
)


def safe_image(path: Path, width: int = 210) -> None:
    if path.exists():
        try:
            st.image(str(path), width=width)
            return
        except Exception:
            pass
    st.markdown("### STATCAL")


def make_display_safe(df: pd.DataFrame) -> pd.DataFrame:
    result = df.copy()
    for column in result.columns:
        if isinstance(result[column].dtype, pd.DatetimeTZDtype):
            result[column] = result[column].dt.strftime("%Y-%m-%d %H:%M:%S UTC")
        elif pd.api.types.is_datetime64_any_dtype(result[column]):
            result[column] = result[column].dt.strftime("%Y-%m-%d %H:%M:%S")
        elif result[column].dtype == "object":
            result[column] = result[column].fillna("").astype(str)
    return result


def make_excel_safe(df: pd.DataFrame) -> pd.DataFrame:
    result = df.copy()
    illegal = re.compile(r"[\x00-\x08\x0B\x0C\x0E-\x1F]")
    for column in result.columns:
        if isinstance(result[column].dtype, pd.DatetimeTZDtype):
            result[column] = result[column].dt.tz_convert("UTC").dt.tz_localize(None)
        elif pd.api.types.is_datetime64_any_dtype(result[column]):
            try:
                result[column] = result[column].dt.tz_localize(None)
            except (TypeError, AttributeError):
                pass
        elif result[column].dtype == "object":
            def clean_value(value: Any) -> Any:
                if isinstance(value, pd.Timestamp):
                    if value.tzinfo is not None:
                        return value.tz_convert("UTC").tz_localize(None)
                    return value
                if isinstance(value, datetime):
                    if value.tzinfo is not None:
                        return value.astimezone().replace(tzinfo=None)
                    return value
                if isinstance(value, str):
                    return illegal.sub("", value)
                return value
            result[column] = result[column].map(clean_value)
    return result


def summary_tables(df: pd.DataFrame) -> Dict[str, pd.DataFrame]:
    total = len(df)
    if total == 0:
        empty = pd.DataFrame(columns=["Category", "Frequency", "Percentage (%)"])
        return {"type": empty, "likes": empty, "users": empty, "year": empty, "top": empty}

    type_table = (
        df["comment_type"].fillna("Unknown").value_counts()
        .rename_axis("Comment Type").reset_index(name="Frequency")
    )
    type_table["Percentage (%)"] = (type_table["Frequency"] / total * 100).round(2)

    likes = pd.to_numeric(df["like_count"], errors="coerce").fillna(0)
    like_group = pd.cut(
        likes,
        bins=[-1, 0, 1, 5, 10, 25, 50, 100, float("inf")],
        labels=["0", "1", "2-5", "6-10", "11-25", "26-50", "51-100", ">100"],
    )
    like_table = like_group.value_counts(sort=False).rename_axis("Like Group").reset_index(name="Frequency")
    like_table["Percentage (%)"] = (like_table["Frequency"] / total * 100).round(2)

    user_table = (
        df["author_username"].fillna("Unknown").value_counts().head(25)
        .rename_axis("Author Username").reset_index(name="Frequency")
    )
    user_table["Percentage (%)"] = (user_table["Frequency"] / total * 100).round(2)

    year_table = (
        pd.to_numeric(df["published_year"], errors="coerce").dropna().astype(int)
        .value_counts().sort_index().rename_axis("Year").reset_index(name="Frequency")
    )
    if not year_table.empty:
        year_table["Percentage (%)"] = (year_table["Frequency"] / total * 100).round(2)

    top = df.copy()
    top["like_count"] = pd.to_numeric(top["like_count"], errors="coerce").fillna(0)
    top = top.sort_values(["like_count", "reply_count"], ascending=[False, False]).head(25)
    top_columns = [
        "author_username", "comment_text", "published_at", "like_count",
        "reply_count", "comment_url",
    ]
    top = top[[column for column in top_columns if column in top.columns]].reset_index(drop=True)
    top.insert(0, "Rank", range(1, len(top) + 1))

    return {"type": type_table, "likes": like_table, "users": user_table, "year": year_table, "top": top}


def style_workbook(workbook) -> None:
    header_fill = PatternFill(start_color=BRAND_COLOR, end_color=BRAND_COLOR, fill_type="solid")
    header_font = Font(color="FFFFFF", bold=True)
    border = Border(
        left=Side(style="thin", color="D9E2F3"), right=Side(style="thin", color="D9E2F3"),
        top=Side(style="thin", color="D9E2F3"), bottom=Side(style="thin", color="D9E2F3"),
    )
    for sheet_name in workbook.sheetnames:
        ws = workbook[sheet_name]
        ws.freeze_panes = "A2"
        if ws.max_row >= 1 and ws.max_column >= 1:
            ws.auto_filter.ref = ws.dimensions
        for cell in ws[1]:
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            cell.border = border
        for row in ws.iter_rows(min_row=2):
            for cell in row:
                cell.alignment = Alignment(vertical="top", wrap_text=True)
                cell.border = border
        for index in range(1, ws.max_column + 1):
            letter = get_column_letter(index)
            max_len = 0
            for cell in ws[letter]:
                if cell.value is not None:
                    max_len = max(max_len, len(str(cell.value)))
            ws.column_dimensions[letter].width = min(max(max_len + 2, 12), 55)


def create_excel_bytes(
    df: pd.DataFrame,
    metadata: Dict[str, Any],
    diagnostics: Dict[str, Any],
    settings: Dict[str, Any],
    summaries: Dict[str, pd.DataFrame],
) -> bytes:
    output = BytesIO()
    metadata_rows = []
    for section, data in [("Metadata", metadata), ("Processing Settings", settings), ("Diagnostics", diagnostics)]:
        for key, value in data.items():
            if isinstance(value, pd.Timestamp):
                value = value.tz_convert("UTC").tz_localize(None) if value.tzinfo else value
            elif isinstance(value, datetime) and value.tzinfo is not None:
                value = value.astimezone().replace(tzinfo=None)
            metadata_rows.append({"Section": section, "Item": key, "Value": value})
    metadata_df = make_excel_safe(pd.DataFrame(metadata_rows))

    with pd.ExcelWriter(output, engine="openpyxl", datetime_format="yyyy-mm-dd hh:mm:ss") as writer:
        metadata_df.to_excel(writer, sheet_name="Metadata", index=False)
        make_excel_safe(df).to_excel(writer, sheet_name="Comment Data", index=False)
        make_excel_safe(summaries["type"]).to_excel(writer, sheet_name="Comment Type", index=False)
        make_excel_safe(summaries["likes"]).to_excel(writer, sheet_name="Like Distribution", index=False)
        make_excel_safe(summaries["users"]).to_excel(writer, sheet_name="Top Commenters", index=False)
        make_excel_safe(summaries["year"]).to_excel(writer, sheet_name="Distribution by Year", index=False)
        make_excel_safe(summaries["top"]).to_excel(writer, sheet_name="Top Liked Comments", index=False)
        style_workbook(writer.book)
    output.seek(0)
    return output.getvalue()


@st.cache_data(show_spinner=False, max_entries=15)
def parse_uploaded_file_cached(file_bytes: bytes, filename: str, remove_duplicates: bool):
    return parse_instagram_mhtml(file_bytes, filename, remove_duplicates)


for key, default in {
    "instagram_df": pd.DataFrame(),
    "instagram_metadata": {},
    "instagram_diagnostics": {},
    "instagram_settings": {},
}.items():
    if key not in st.session_state:
        st.session_state[key] = default

with st.container():
    left, right = st.columns([1, 4])
    with left:
        safe_image(LOGO_PATH)
    with right:
        st.title(APP_NAME)
        st.subheader(APP_TITLE)
        st.caption(
            "Extract Instagram comments from a locally saved MHTML file or collect them "
            "from a public Instagram post or reel URL, then inspect and export the dataset."
        )

st.markdown(f"**Website:** [{WEBSITE_URL}]({WEBSITE_URL})  \n**{APP_UPDATED}**\n\n---")

upload_tab, live_tab, preview_tab, summary_tab, download_tab, guide_tab = st.tabs(
    [
        "1. Upload MHTML",
        "2. Live URL Scraping",
        "3. Dataset Preview",
        "4. Summary and Charts",
        "5. Download Data",
        "6. User Guide",
    ]
)

with upload_tab:
    st.subheader("Extract Comments from an Instagram MHTML File")
    st.markdown(
        '<div class="statcal-card">Upload an Instagram page saved as <b>Webpage, Single File</b> '
        '(<b>.mhtml</b> or <b>.mht</b>). The application processes only the comments that were '
        'actually loaded before the page was saved.</div>',
        unsafe_allow_html=True,
    )
    uploaded_file = st.file_uploader("Instagram MHTML file", type=["mhtml", "mht"])
    remove_duplicates = st.checkbox("Remove duplicate comments", value=True, key="upload_dedup")
    col_a, col_b = st.columns([1, 4])
    with col_a:
        process_upload = st.button("Process MHTML", use_container_width=True, type="primary")
    with col_b:
        clear = st.button("Clear Current Dataset", use_container_width=False)

    if clear:
        st.session_state.instagram_df = pd.DataFrame()
        st.session_state.instagram_metadata = {}
        st.session_state.instagram_diagnostics = {}
        st.session_state.instagram_settings = {}
        st.success("The current dataset has been cleared.")

    if process_upload:
        if uploaded_file is None:
            st.warning("Upload an .mhtml or .mht file first.")
        else:
            try:
                with st.spinner("Reading the MHTML file and extracting Instagram comments..."):
                    df, metadata, diagnostics = parse_uploaded_file_cached(
                        uploaded_file.getvalue(), uploaded_file.name, remove_duplicates
                    )
                st.session_state.instagram_df = df
                st.session_state.instagram_metadata = metadata
                st.session_state.instagram_diagnostics = diagnostics
                st.session_state.instagram_settings = {
                    "Extraction Method": "MHTML Upload",
                    "Remove Duplicates": remove_duplicates,
                    "Processed At": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                }
                if df.empty:
                    st.warning(
                        "No comment cards were extracted. Open the Instagram post, load the comments, "
                        "and save the page again as Webpage, Single File."
                    )
                else:
                    st.success(f"Extraction completed. {len(df):,} comments were retained.")
            except Exception as exc:
                st.exception(exc)

    if st.session_state.instagram_metadata:
        metadata = st.session_state.instagram_metadata
        diagnostics = st.session_state.instagram_diagnostics
        st.markdown("---")
        st.subheader("Post and Extraction Information")
        metrics = st.columns(4)
        metrics[0].metric("Comments Retained", f"{len(st.session_state.instagram_df):,}")
        metrics[1].metric("Candidate Cards", f"{diagnostics.get('Candidate Cards Detected', 0):,}")
        metrics[2].metric("Post Likes", metadata.get("Post Like Count") or "-")
        metrics[3].metric("Post Owner", metadata.get("Post Owner") or "-")
        st.write(f"**Post URL:** {metadata.get('Source URL', '')}")
        st.write(f"**Post shortcode:** {metadata.get('Post Shortcode', '')}")
        st.write(f"**Parser strategy:** {diagnostics.get('Parser Strategy', '')}")

with live_tab:
    st.subheader("Collect Comments from a Public Instagram URL")
    st.warning(
        "Live extraction is best effort. Instagram can require login, display CAPTCHA, limit access, "
        "or change its page structure. MHTML upload is recommended for reproducible research."
    )
    with st.form("live_instagram_form"):
        instagram_url = st.text_input(
            "Instagram post or reel URL",
            placeholder="https://www.instagram.com/p/POST_SHORTCODE/",
        )
        c1, c2, c3 = st.columns(3)
        with c1:
            target_comments = st.number_input("Target number of comments", 1, 50_000, 100, 25)
        with c2:
            max_scroll_rounds = st.number_input("Maximum scroll rounds", 1, 500, 30, 5)
        with c3:
            wait_seconds = st.number_input("Wait between rounds (seconds)", 0.5, 15.0, 2.0, 0.5)
        c4, c5, c6 = st.columns(3)
        with c4:
            browser_mode = st.selectbox("Browser mode", ["Headless", "Visible browser"])
        with c5:
            initial_wait = st.number_input("Initial waiting time (seconds)", 1, 180, 8, 1)
        with c6:
            load_replies = st.checkbox("Attempt to open replies", value=False)
        run_live = st.form_submit_button("Start Live Scraping", use_container_width=True)

    if run_live:
        try:
            with st.spinner("Opening Instagram and collecting loaded comments..."):
                df, metadata, diagnostics = scrape_instagram_url(
                    url=instagram_url,
                    target_comments=int(target_comments),
                    max_scroll_rounds=int(max_scroll_rounds),
                    wait_seconds=float(wait_seconds),
                    initial_wait_seconds=int(initial_wait),
                    headless=browser_mode == "Headless",
                    load_replies=bool(load_replies),
                )
            st.session_state.instagram_df = df
            st.session_state.instagram_metadata = metadata
            st.session_state.instagram_diagnostics = diagnostics
            st.session_state.instagram_settings = {
                "Extraction Method": "Live URL Scraping",
                "Target Comments": int(target_comments),
                "Maximum Scroll Rounds": int(max_scroll_rounds),
                "Wait Between Rounds": float(wait_seconds),
                "Browser Mode": browser_mode,
                "Attempt to Open Replies": bool(load_replies),
                "Processed At": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            }
            if df.empty:
                st.warning(
                    "Instagram did not expose comment cards. Try Visible browser mode, sign in when the "
                    "browser opens, increase the initial waiting time, or use MHTML upload."
                )
            else:
                st.success(f"Live scraping completed. {len(df):,} comments were retained.")
        except Exception as exc:
            st.exception(exc)

with preview_tab:
    st.subheader("Instagram Comment Dataset")
    df = st.session_state.instagram_df
    if df.empty:
        st.info("No dataset is available. Process an MHTML file or run live URL scraping first.")
    else:
        metric_cols = st.columns(4)
        metric_cols[0].metric("Comments", f"{len(df):,}")
        metric_cols[1].metric("Total Comment Likes", f"{pd.to_numeric(df['like_count'], errors='coerce').fillna(0).sum():,.0f}")
        metric_cols[2].metric("Comments with Replies", f"{(pd.to_numeric(df['reply_count'], errors='coerce').fillna(0) > 0).sum():,}")
        metric_cols[3].metric("Unique Authors", f"{df['author_username'].nunique(dropna=True):,}")

        f1, f2, f3 = st.columns([2, 1, 1])
        with f1:
            keyword = st.text_input("Search author or comment text")
        with f2:
            minimum_likes = st.number_input("Minimum likes", min_value=0, value=0, step=1)
        with f3:
            available_types = sorted(df["comment_type"].dropna().astype(str).unique().tolist())
            selected_types = st.multiselect("Comment type", available_types, default=available_types)

        filtered = df.copy()
        if keyword.strip():
            mask = (
                filtered["author_username"].fillna("").str.contains(keyword, case=False, regex=False)
                | filtered["comment_text"].fillna("").str.contains(keyword, case=False, regex=False)
            )
            filtered = filtered[mask]
        filtered = filtered[pd.to_numeric(filtered["like_count"], errors="coerce").fillna(0) >= minimum_likes]
        if selected_types:
            filtered = filtered[filtered["comment_type"].astype(str).isin(selected_types)]
        else:
            filtered = filtered.iloc[0:0]

        st.caption(f"Displaying {len(filtered):,} of {len(df):,} comments.")
        st.dataframe(make_display_safe(filtered), use_container_width=True, height=620)

        with st.expander("Column information", expanded=False):
            info = pd.DataFrame({
                "Column": df.columns,
                "Data Type": [str(df[column].dtype) for column in df.columns],
                "Missing Values": [int(df[column].isna().sum()) for column in df.columns],
            })
            st.dataframe(info, use_container_width=True)

with summary_tab:
    st.subheader("Summary Tables and Visualizations")
    df = st.session_state.instagram_df
    if df.empty:
        st.info("No dataset is available.")
    else:
        summaries = summary_tables(df)
        tab_type, tab_likes, tab_users, tab_year, tab_top = st.tabs(
            ["Comment Type", "Like Distribution", "Top Commenters", "Distribution by Year", "Top Liked Comments"]
        )
        with tab_type:
            a, b = st.columns([1, 1.4])
            with a:
                st.dataframe(summaries["type"], use_container_width=True)
            with b:
                fig, ax = plt.subplots(figsize=(9, 5))
                table = summaries["type"]
                bars = ax.bar(table["Comment Type"].astype(str), table["Frequency"])
                ax.set_title("Instagram Comment Type Distribution")
                ax.set_xlabel("Comment Type")
                ax.set_ylabel("Frequency")
                ax.grid(axis="y", linestyle="--", alpha=0.3)
                for bar, value in zip(bars, table["Frequency"]):
                    ax.text(bar.get_x() + bar.get_width()/2, bar.get_height(), str(int(value)), ha="center", va="bottom")
                fig.tight_layout()
                st.pyplot(fig)
                plt.close(fig)
        with tab_likes:
            a, b = st.columns([1, 1.4])
            with a:
                st.dataframe(summaries["likes"], use_container_width=True)
            with b:
                fig, ax = plt.subplots(figsize=(9, 5))
                table = summaries["likes"]
                bars = ax.bar(table["Like Group"].astype(str), table["Frequency"])
                ax.set_title("Distribution of Comment Likes")
                ax.set_xlabel("Like Group")
                ax.set_ylabel("Frequency")
                ax.grid(axis="y", linestyle="--", alpha=0.3)
                for bar, value in zip(bars, table["Frequency"]):
                    ax.text(bar.get_x() + bar.get_width()/2, bar.get_height(), str(int(value)), ha="center", va="bottom")
                fig.tight_layout()
                st.pyplot(fig)
                plt.close(fig)
        with tab_users:
            st.dataframe(summaries["users"], use_container_width=True)
        with tab_year:
            if summaries["year"].empty:
                st.info("No exact or derived year is available.")
            else:
                st.dataframe(summaries["year"], use_container_width=True)
        with tab_top:
            st.dataframe(make_display_safe(summaries["top"]), use_container_width=True, height=550)

with download_tab:
    st.subheader("Download Extracted Instagram Comments")
    df = st.session_state.instagram_df
    if df.empty:
        st.info("No dataset is available for download.")
    else:
        summaries = summary_tables(df)
        excel_data = create_excel_bytes(
            df,
            st.session_state.instagram_metadata,
            st.session_state.instagram_diagnostics,
            st.session_state.instagram_settings,
            summaries,
        )
        shortcode = st.session_state.instagram_metadata.get("Post Shortcode") or "instagram_post"
        safe_shortcode = re.sub(r"[^A-Za-z0-9_-]+", "_", str(shortcode))
        st.markdown(
            """
            The Excel workbook contains:

            1. **Metadata** — post information, settings, and extraction diagnostics.
            2. **Comment Data** — the complete extracted comment dataset.
            3. **Comment Type** — comment and reply distribution.
            4. **Like Distribution** — grouped comment-like distribution.
            5. **Top Commenters** — authors with the highest number of loaded comments.
            6. **Distribution by Year** — exact or approximately derived comment years.
            7. **Top Liked Comments** — comments ranked by likes and reply count.
            """
        )
        st.download_button(
            "Download Excel Workbook (.xlsx)",
            data=excel_data,
            file_name=f"instagram_comments_{safe_shortcode}.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            use_container_width=True,
        )
        st.download_button(
            "Download Raw Comment Data (.csv)",
            data=make_excel_safe(df).to_csv(index=False).encode("utf-8-sig"),
            file_name=f"instagram_comments_{safe_shortcode}.csv",
            mime="text/csv",
            use_container_width=True,
        )

with guide_tab:
    st.subheader("User Guide")
    st.markdown(
        """
        ### Recommended MHTML workflow

        1. Open a public Instagram post or reel in Google Chrome or Microsoft Edge.
        2. Sign in to Instagram when required.
        3. Open the comment panel and repeatedly load or scroll through the comments.
        4. Open **View replies** when reply text must be included.
        5. Expand shortened comment text when an expansion control is available.
        6. Press **Ctrl+S** and select **Webpage, Single File (*.mhtml)**.
        7. Upload the saved file in the first tab and process it.

        ### Important limitations

        - An MHTML file stores only the content that was loaded when the page was saved.
        - The displayed total comment count can be much larger than the number of comment cards stored in the file.
        - Replies that were not opened are normally not included.
        - Instagram can change its HTML structure. The extractor uses multiple fallback strategies, but future changes may require parser updates.
        - Live URL scraping can be interrupted by login requirements, CAPTCHA, rate limits, regional restrictions, or account-security checks.
        - Follow Instagram's terms, applicable law, research ethics, privacy requirements, and institutional approval rules.

        ### Running the desktop application manually

        ```bash
        python -m venv .venv
        .venv\\Scripts\\python -m pip install -r requirements.txt
        .venv\\Scripts\\python -m playwright install chromium
        .venv\\Scripts\\python -m streamlit run main.py
        ```
        """
    )
