#!/usr/bin/env python3

import argparse
import csv
import io
import json
import re
import urllib.request
from pathlib import Path

# Github repo with data
SOURCE_OWNER = "beefsack"
SOURCE_REPO = "bgg-ranking-historicals"
SOURCE_BRANCH = "master"
API_BASE = "https://api.github.com"

GAMES_DIR = Path("../games")
STATE_DIR = Path("../.state")
STATE_FILE = STATE_DIR / "last_processed_date"

NUM_SOURCE_FILES = 20
TOP_N = 100
TRACKING_START_DATE = "2020-01-01"

# This is used to get information about the repo itself
def fetch_json(url):
    request = urllib.request.Request(
        url,
        headers = {
            "Accept": "application/vnd.github+json",
            "User-Agent": "bgg-ranking-history"
        }
    )
    with urllib.request.urlopen(request, timeout=60) as response:
        return json.loads(response.read().decode("utf-8"))

def fetch_text(url):
    print(f"Fetching {url}")
    request = urllib.request.Request(
        url,
        headers={"User-Agent":"bgg-ranking-history"}
    )
    with urllib.request.urlopen(request, timeout=60) as response:
        return response.read().decode("utf-8-sig")

def get_source_files(quantity):

    min_date = get_last_processed_date() or TRACKING_START_DATE

    #get repo file tree
    encoded_branch = urllib.parse.quote(SOURCE_BRANCH, safe="")
    tree_url = (
        f"{API_BASE}/repos/{SOURCE_OWNER}/{SOURCE_REPO}"
        f"/git/trees/{encoded_branch}?recursive=1"
    )
    tree = fetch_json(tree_url)

    if tree.get("truncated"):
        raise RuntimeError("GitHub returned a truncated repository tree.")

    pattern = re.compile(r"^\d{4}-\d{2}-\d{2}\.csv$")
    filenames = [
        item["path"]
        for item in tree["tree"]
        if item["type"] == "blob"
        and pattern.match(item["path"])
        and item["path"][:10] >= min_date
    ]

    filenames.sort()

    if not filenames:
        raise RuntimeError("No source CSVs found")

    return filenames[:quantity]

def load_games(filename):
    encoded_branch = urllib.parse.quote(SOURCE_BRANCH, safe="")
    encoded_filename = urllib.parse.quote(filename, safe="/")

    url = (
        f"https://raw.githubusercontent.com/"
        f"{SOURCE_OWNER}/{SOURCE_REPO}/"
        f"{encoded_branch}/{encoded_filename}"
    )

    content = fetch_text(url)
    reader = csv.DictReader(io.StringIO(content))

    if not reader.fieldnames:
        raise RuntimeError(f"Missing CSV header in {filename}")

    games = {}

    for row in reader:

        try:
            game_id = int(row["ID"])
            rank = int(row["Rank"])
            title = row["Name"];
        except (ValueError, TypeError, KeyError):
            continue

        if game_id <= 0 or rank <=0:
            continue
        games[game_id] = {"rank": rank, "title": title}

    return games

def load_history(path):

    history = {}

    if not path.exists():
        return history()

    with path.open("r", newline="", encoding="utf-8") as file:
        reader = csv.DictReader(file)

        for row in reader:
            try:
                date = row["Date"]
                rank = int(row["Rank"])
                history[date] = rank
            except (KeyError, ValueError, TypeError):
                continue
    return history

def save_history(game_id, history):
    path = GAMES_DIR / f"{game_id}.csv"

    with path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.writer(file)
        writer.writerow(["Date", "Rank"])

        for date in sorted(history):
            writer.writerow([date, history[date]])

def get_last_processed_date():
    if not STATE_FILE.exists():
        return None

    return STATE_FILE.read_text(encoding="utf-8").strip() or None

def save_last_processed_date(date):
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(date + "\n", encoding="utf-8")

def save_game_meta(game_meta):
    path = GAMES_DIR / "game_meta.csv"

    with path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.writer(file)
        writer.writerow(["Game ID", "Title"])

        for game_id, title in game_meta.items():
            writer.writerow([game_id, title])

def main(force=False, num_days=NUM_SOURCE_FILES):
    GAMES_DIR.mkdir(parents=True, exist_ok=True)
    last_processed = get_last_processed_date()

    print ("Getting CSV files from source repo")

    source_files = get_source_files(num_days)

    print(f"Foudn {len(source_files)} source files")

    new_files = [
        filename
        for filename in source_files
        if last_processed is None
        or filename > last_processed
    ]    

    if not new_files:
        print("No new files to process")
        return

    print(f"Processing {len(new_files)} new source files")

    histories = {}

    for path in GAMES_DIR.glob("*.csv"):
        if path.stem.isdigit():
            game_id = int(path.stem)
            histories[game_id] = load_history(path)

    previous_ranks = {}

    for game_id, history in histories.items():
        if history:
            latest_date = max(history)
            previous_ranks[game_id] = history[latest_date]

    changed_games = set()

    for filename in new_files:
        date = filename[:-4]

        print(f"Processing {date}...")



        current_top_games = load_games(filename)

        new_game_ids = {
            game_id
            for game_id, game in current_top_games.items()
            if game["rank"] <= TOP_N
        }

        tracked_game_ids = (
            set(previous_ranks.keys())
            | new_game_ids
        )

        game_meta = {};

        for game_id in tracked_game_ids:
            current_rank = current_top_games.get(game_id, {"rank": 0, "title": ""})["rank"]
            previous_rank = previous_ranks.get(game_id)
            title = current_top_games.get(game_id, {"title": None})["title"]
            

            # As far as I can tell this only happens if a game is in the top 100 and then gets merged with another ID
            if title is None:
                continue

            game_meta[game_id] = title
        

            if previous_rank is None:
                if current_rank == 0:
                    continue
            elif current_rank == previous_rank:
                continue

            if game_id not in histories:
                histories[game_id] = {}


            histories[game_id][date] = current_rank

            previous_ranks[game_id] = current_rank
            changed_games.add(game_id)

    updated_games = 0

    if (force):    
        for game_id in tracked_game_ids:
            save_history(game_id, histories[game_id])
            updated_games += 1
    else:
        for game_id in sorted(changed_games):
            save_history(game_id, histories[game_id])
            updated_games += 1

    save_game_meta(game_meta);
    save_last_processed_date(new_files[-1][:10])

    print()
    print(f"Updated {updated_games} game histories.")
    print(f"Last processed date: {new_files[-1][:10]}")
  
  
if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--days", type=int, default=NUM_SOURCE_FILES)
    args = parser.parse_args()
    main(force=args.force, num_days = args.days)