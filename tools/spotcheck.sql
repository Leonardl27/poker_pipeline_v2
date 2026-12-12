-- Fixed spot-check query for poker.db.
-- Run with:  python tools/db_safety.py snapshot
-- The output is saved in the vault and compared with the previous run.
-- Any change you can't explain (other than a new session you just added)
-- means: stop, investigate, and roll back from a backup if needed.
-- Keep this query stable so outputs stay comparable over time.

-- 1. Row counts per table
SELECT 'rows' AS section, 'games'             AS item, COUNT(*) AS value FROM games
UNION ALL SELECT 'rows', 'hands',             COUNT(*) FROM hands
UNION ALL SELECT 'rows', 'hand_players',      COUNT(*) FROM hand_players
UNION ALL SELECT 'rows', 'hand_results',      COUNT(*) FROM hand_results
UNION ALL SELECT 'rows', 'events',            COUNT(*) FROM events
UNION ALL SELECT 'rows', 'community_cards',   COUNT(*) FROM community_cards
UNION ALL SELECT 'rows', 'players',           COUNT(*) FROM players
UNION ALL SELECT 'rows', 'canonical_players', COUNT(*) FROM canonical_players
UNION ALL SELECT 'rows', 'player_mappings',   COUNT(*) FROM player_mappings;

-- 2. Grand total of all net gains. Not exactly 0 in this data, so don't
--    expect 0; just watch that it only moves when a session is added.
SELECT 'check' AS section, 'sum_net_gain_all_hands' AS item,
       COALESCE(SUM(net_gain), 0) AS value
FROM hand_players;

-- 3. Per-player net totals (canonical names), in cents, plus games and hands
SELECT 'player' AS section,
       vhp.name AS item,
       SUM(vhp.net_gain) || ' cents, ' ||
       COUNT(DISTINCT h.game_id) || ' games, ' ||
       COUNT(DISTINCT vhp.hand_id) || ' hands' AS value
FROM v_hand_players vhp
JOIN hands h ON vhp.hand_id = h.id
GROUP BY vhp.cid
ORDER BY vhp.name;
