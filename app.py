import re
from pathlib import Path
from typing import Iterable

import pandas as pd
import streamlit as st

st.set_page_config(page_title="Death & Co Recipe Explorer", layout="wide")

LOCAL_CSV = Path("data/death-and-co-raw-data.csv")
RAW_URL = "https://raw.githubusercontent.com/williaster/cocktail/master/static/data/death-and-co-raw-data.csv"

# What you want to filter by in the UI (tags, not just top-level families)
CURATED_SPIRIT_TAGS = [
    "GIN",
    "RUM",
    "WHISKEY",
    "BRANDY",
    "VODKA",
    "AGAVE",
    "TEQUILA",
    "MEZCAL",
    "CACHAÇA",
    "VERMOUTH",
    "SHERRY",
    "WINE",
    "BEER",
    "ABSINTHE",
    "AMARO",
    "LIQUEUR",
    "BITTERS",
]

# ----------------------------
# Helpers
# ----------------------------
def _is_int_like(x: str) -> bool:
    x = (x or "").strip()
    return bool(re.fullmatch(r"\d+", x))


def _clean_join(parts: Iterable[str]) -> str:
    parts = [str(p).strip() for p in parts if str(p).strip()]
    return re.sub(r"\s+", " ", " ".join(parts)).strip()


def _split_author_year_from_commentary(commentary: str) -> tuple[str, str | None]:
    c = (commentary or "").strip()
    if not c:
        return "", None

    m = re.match(r"^([A-ZÀ-ÖØ-Ý'’\-\.\s]+?)\s+((19|20)\d{2})\s*(.*)$", c)
    if not m:
        return c, None

    author = re.sub(r"\s+", " ", m.group(1).strip(" -—"))
    year = m.group(2)
    rest = (m.group(4) or "").strip()
    author_year = f"{author} {year}".strip()
    return rest, (author_year if author_year else None)


def _quantity_display(q: str) -> str:
    q = (q or "").strip()
    if not q:
        return ""
    q_lc = q.lower()
    if q_lc in {"rinse", "remainder"}:
        return q_lc
    if re.fullmatch(r"\.\d+", q):
        q = "0" + q
    if re.fullmatch(r"\d+(\.\d+)?", q):
        return f"{q} oz"
    return q


def family_from_type(t: str) -> str | None:
    t = (t or "").strip()
    if not t:
        return None
    fam = t.split("(", 1)[0].strip()
    fam = re.sub(r"\s+", " ", fam).upper()
    if fam == "WHISKY":
        fam = "WHISKEY"
    return fam or None


def tags_from_type(t: str) -> set[str]:
    """
    Extract filter tags from ingredient_type.

    Examples:
      "GIN (LONDON DRY)"            -> {"GIN"}
      "AGAVE (TEQUILA BLANCO)"      -> {"AGAVE", "TEQUILA"}
      "AGAVE (MEZCAL)"              -> {"AGAVE", "MEZCAL"}
      "WHISKEY (RYE)"               -> {"WHISKEY"}
      "CACHAÇA" (no parens)         -> {"CACHAÇA"}  (family_from_type returns "CACHAÇA")
    """
    t = (t or "").strip()
    if not t:
        return set()

    tags: set[str] = set()

    fam = family_from_type(t)
    if fam:
        tags.add(fam)

    # Look inside parentheses for subtype hints
    m = re.search(r"\(([^)]*)\)", t)
    inside = (m.group(1) if m else "").upper()

    # Promote common subtypes to their own tags
    if "TEQUILA" in inside:
        tags.add("TEQUILA")
        tags.add("AGAVE")
    if "MEZCAL" in inside:
        tags.add("MEZCAL")
        tags.add("AGAVE")

    # Some datasets may have these as families already; harmless to add
    if "CACHA" in t.upper():  # handles CACHAÇA even if encoded oddly
        tags.add("CACHAÇA")

    return tags


# ----------------------------
# Parsing + normalization
# ----------------------------
@st.cache_data
def load_and_normalize() -> pd.DataFrame:
    path_or_url = str(LOCAL_CSV) if LOCAL_CSV.exists() else RAW_URL

    raw = pd.read_csv(
        path_or_url,
        header=None,
        dtype=str,
        keep_default_na=False,
        engine="python",
    )

    rows: list[dict] = []
    last_key: tuple[int, str] | None = None  # (page_num, cocktail)

    for _, r in raw.iterrows():
        vals = [str(v).strip() for v in r.tolist()]
        if not any(vals):
            continue

        while len(vals) < 7:
            vals.append("")

        rownum = vals[0]
        page_raw = vals[1]
        cocktail = vals[2]
        ingredient = vals[3]
        ingredient_type = vals[4]
        quantity_raw = vals[5]

        instruction = vals[6] if len(vals) > 6 else ""
        commentary = _clean_join(vals[7:]) if len(vals) > 7 else ""

        instruction = _clean_join([instruction])
        commentary = _clean_join([commentary])

        # Continuation rows: blank cocktail+ingredient but some text exists
        if (not cocktail and not ingredient) and (instruction or commentary) and last_key is not None:
            rows.append(
                {
                    "page_num": last_key[0],
                    "cocktail": last_key[1],
                    "ingredient": "",
                    "ingredient_type": "",
                    "quantity_raw": "",
                    "instruction": instruction,
                    "commentary": commentary,
                }
            )
            continue

        # Ingredient rows
        if not (_is_int_like(rownum) and _is_int_like(page_raw)):
            continue

        page_num = int(page_raw)
        if not cocktail or not ingredient:
            continue

        rows.append(
            {
                "page_num": page_num,
                "cocktail": cocktail.strip(),
                "ingredient": ingredient.strip(),
                "ingredient_type": ingredient_type.strip(),
                "quantity_raw": quantity_raw.strip(),
                "instruction": instruction,
                "commentary": commentary,
            }
        )
        last_key = (page_num, cocktail.strip())

    df = pd.DataFrame(rows)
    if df.empty:
        return pd.DataFrame(
            columns=[
                "page_num",
                "cocktail",
                "ingredient",
                "ingredient_type",
                "quantity_raw",
                "instruction",
                "commentary",
            ]
        )

    df["page_num"] = pd.to_numeric(df["page_num"], errors="coerce").astype("Int64")
    return df


@st.cache_data
def build_recipes(df: pd.DataFrame) -> pd.DataFrame:
    if df.empty:
        return pd.DataFrame(
            columns=[
                "page_num",
                "cocktail",
                "ingredients",
                "types",
                "spirit_tags",
                "instructions",
                "commentary",
                "author_year",
                "ingredient_lines",
                "ingredients_lc",
                "spirit_tags_lc",
                "all_text",
            ]
        )

    ingr_df = df[df["ingredient"].astype(str).str.strip() != ""].copy()

    def uniq_list(s: pd.Series) -> list[str]:
        vals = [v for v in s.astype(str).tolist() if v.strip()]
        seen, out = set(), []
        for v in vals:
            if v not in seen:
                seen.add(v)
                out.append(v)
        return out

    def join_text(s: pd.Series) -> str:
        vals = [v.strip() for v in s.astype(str).tolist() if v.strip()]
        out = []
        last = None
        for v in vals:
            if v != last:
                out.append(v)
            last = v
        return re.sub(r"\s+", " ", " ".join(out)).strip()

    base = (
        df.groupby(["page_num", "cocktail"], dropna=False)
        .agg(
            instructions=("instruction", join_text),
            commentary=("commentary", join_text),
        )
        .reset_index()
    )

    ingr = (
        ingr_df.groupby(["page_num", "cocktail"], dropna=False)
        .agg(
            ingredients=("ingredient", uniq_list),
            types=("ingredient_type", uniq_list),
        )
        .reset_index()
    )

    recipes = base.merge(ingr, on=["page_num", "cocktail"], how="left")
    recipes["ingredients"] = recipes["ingredients"].apply(lambda x: x if isinstance(x, list) else [])
    recipes["types"] = recipes["types"].apply(lambda x: x if isinstance(x, list) else [])

    # ingredient lines w/ quantities (preserve row order)
    def build_lines(group: pd.DataFrame) -> list[str]:
        lines = []
        for _, row in group.iterrows():
            ing = str(row["ingredient"]).strip()
            if not ing:
                continue
            typ = str(row["ingredient_type"]).strip()
            q = _quantity_display(str(row["quantity_raw"]).strip())
            if q:
                line = f"{q} — {ing}"
            else:
                line = ing
            if typ:
                line += f" [{typ}]"
            lines.append(line)
        return lines

    lines_df = (
        ingr_df.groupby(["page_num", "cocktail"], dropna=False, sort=False)
        .apply(build_lines)
        .reset_index(name="ingredient_lines")
    )
    recipes = recipes.merge(lines_df, on=["page_num", "cocktail"], how="left")
    recipes["ingredient_lines"] = recipes["ingredient_lines"].apply(lambda x: x if isinstance(x, list) else [])

    # spirit tags derived from types (includes TEQUILA/MEZCAL promotion)
    def tags_for_types(types: list[str]) -> list[str]:
        tags = set()
        for t in types:
            tags |= tags_from_type(t)
        # deterministic ordering: curated first, then remaining
        ordered = [t for t in CURATED_SPIRIT_TAGS if t in tags] + sorted(tags - set(CURATED_SPIRIT_TAGS))
        return ordered

    recipes["spirit_tags"] = recipes["types"].apply(tags_for_types)

    # author/year
    cleaned_commentary = []
    author_years = []
    for c in recipes["commentary"].astype(str).tolist():
        rest, ay = _split_author_year_from_commentary(c)
        cleaned_commentary.append(rest)
        author_years.append(ay or "")
    recipes["commentary"] = cleaned_commentary
    recipes["author_year"] = author_years

    recipes["ingredients_lc"] = recipes["ingredients"].apply(lambda xs: [x.lower() for x in xs])
    recipes["spirit_tags_lc"] = recipes["spirit_tags"].apply(lambda xs: [x.lower() for x in xs])

    recipes["all_text"] = (
        recipes["cocktail"].astype(str).str.lower()
        + " " + recipes["instructions"].astype(str).str.lower()
        + " " + recipes["commentary"].astype(str).str.lower()
        + " " + recipes["author_year"].astype(str).str.lower()
        + " " + recipes["ingredients"].apply(lambda xs: " | ".join(xs).lower())
        + " " + recipes["types"].apply(lambda xs: " | ".join(xs).lower())
    )

    return recipes


# ----------------------------
# UI + filters
# ----------------------------
df = load_and_normalize()
recipes = build_recipes(df)

st.title("Death & Co Recipe Explorer")
st.caption(
    "Spirit filter uses tags derived from ingredient_type. "
    "Agave recipes can also be tagged as TEQUILA/MEZCAL if present in parentheses."
)

all_ingredients = sorted({x for lst in recipes.get("ingredients", []) for x in (lst or [])}) if not recipes.empty else []
observed_tags = sorted({x for lst in recipes.get("spirit_tags", []) for x in (lst or [])}) if not recipes.empty else []

tag_options = [t for t in CURATED_SPIRIT_TAGS if t in observed_tags]
if not tag_options:
    tag_options = observed_tags

with st.sidebar:
    st.header("Filters")

    name_q = st.text_input("Cocktail name contains", value="").strip().lower()

    tag_mode = st.radio("Spirit tags match", options=["ALL (AND)", "ANY (OR)"], horizontal=True)
    default_tags = ["GIN"] if "GIN" in tag_options else []
    spirit_tags = st.multiselect("Spirit tags", options=tag_options, default=default_tags)

    ing_mode = st.radio("Ingredient match", options=["ALL (AND)", "ANY (OR)"], horizontal=True)
    default_ings = ["RASPBERRIES"] if "RASPBERRIES" in all_ingredients else []
    chosen_ingredients = st.multiselect("Ingredients", options=all_ingredients, default=default_ings)

    exclude_ingredients = st.multiselect("Exclude ingredients", options=all_ingredients, default=[])

    q = st.text_input("Free-text search (optional)", value="").strip().lower()

    with st.expander("Debug"):
        src = str(LOCAL_CSV) if LOCAL_CSV.exists() else RAW_URL
        st.write("CSV source:", src)
        st.write("Parsed rows:", len(df))
        st.write("Recipes:", len(recipes))
        st.write("Tag options:", tag_options)
        if not df.empty:
            st.dataframe(df.head(20), use_container_width=True)

f = recipes.copy() if not recipes.empty else recipes

if name_q:
    f = f[f["cocktail"].astype(str).str.lower().str.contains(re.escape(name_q), regex=True)]

if spirit_tags:
    tags_lc = [t.lower() for t in spirit_tags]
    if tag_mode.startswith("ALL"):
        for t in tags_lc:
            f = f[f["spirit_tags_lc"].apply(lambda xs: t in xs)]
    else:
        f = f[f["spirit_tags_lc"].apply(lambda xs: any(t in xs for t in tags_lc))]

if chosen_ingredients:
    ings_lc = [x.lower() for x in chosen_ingredients]
    if ing_mode.startswith("ALL"):
        for ing in ings_lc:
            f = f[f["ingredients_lc"].apply(lambda xs: ing in xs)]
    else:
        f = f[f["ingredients_lc"].apply(lambda xs: any(ing in xs for ing in ings_lc))]

if exclude_ingredients:
    excl = {i.lower() for i in exclude_ingredients}
    f = f[~f["ingredients_lc"].apply(lambda xs: any(x in excl for x in xs))]

if q:
    f = f[f["all_text"].str.contains(re.escape(q), regex=True)]

c1, c2, c3 = st.columns(3)
c1.metric("Recipes matched", len(f))
c2.metric("Unique cocktail names", f["cocktail"].nunique() if not f.empty else 0)
c3.metric("Pages (unique)", f["page_num"].nunique() if not f.empty else 0)

st.subheader("Results")
if f.empty:
    st.warning("No recipes match the current filters.")
else:
    for _, row in f.sort_values(["cocktail", "page_num"], na_position="last").iterrows():
        page = "—" if pd.isna(row["page_num"]) else str(int(row["page_num"]))
        tags = ", ".join(row.get("spirit_tags", [])) if row.get("spirit_tags") else "—"
        title = f"{row['cocktail']} (p. {page}) — {tags}"

        with st.expander(title):
            st.markdown("**Ingredients (measured)**")
            lines = row.get("ingredient_lines", [])
            if lines:
                st.markdown("\n".join([f"- {line}" for line in lines]))
            else:
                st.write(row.get("ingredients", []))

            if row.get("instructions"):
                st.markdown("**Instructions**")
                st.write(row["instructions"])

            if row.get("author_year"):
                st.markdown("**Author / Year**")
                st.write(row["author_year"])

            if row.get("commentary"):
                st.markdown("**Commentary**")
                st.write(row["commentary"])

st.subheader("Export")
export_cols = [
    "page_num",
    "cocktail",
    "spirit_tags",
    "ingredients",
    "types",
    "ingredient_lines",
    "instructions",
    "author_year",
    "commentary",
]
export_df = f[export_cols].copy() if (not f.empty and all(c in f.columns for c in export_cols)) else f
st.download_button(
    "Download filtered recipes (CSV)",
    data=export_df.to_csv(index=False).encode("utf-8") if not export_df.empty else b"",
    file_name="death-and-co-filtered-recipes.csv",
    mime="text/csv",
)