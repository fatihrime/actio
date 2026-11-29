-- TAKE, KEEP or GIVE_BACK a place among what one subject has under way at once
-- (at_once.py), counted as leases that run out.
--
-- KEYS[1]: the subject's set: a member for each holder that has a place, scored by the
--          moment (ms) its lease runs out.
-- ARGV: 'take', 'keep' or 'give_back', then the holder; for 'take' and 'keep' now (ms)
--       and how long (ms) a lease lasts; for 'take' the most that may be held at once.
-- Reply: 'take': 1 when the holder has a place, 0 when it was refused and nothing was
--        kept. 'keep' and 'give_back': 0.
--
-- 'take' first drops every lease that ran out, at `now` or before: its holder's process
-- died, or couldn't renew it. A holder that has a place already is told so again, its
-- lease renewed, and takes no second one. 'keep' renews the holder's lease, and adds it
-- when it is missing: a Valkey that lost the set hears of what is under way again.
-- 'give_back' removes it, and changes nothing a second time.
--
-- The set's key expires a lease's length after the last lease written to it, so nothing
-- is left of a subject that asks no more; and a set left empty is no key, as Valkey keeps
-- none.
--
-- Numbers are written with string.format('%d'), never tostring(), which keeps only 14
-- significant digits.
local op = ARGV[1]
local holder = ARGV[2]
local key = KEYS[1]

local function lease(now, ttl)
  redis.call('ZADD', key, string.format('%d', now + ttl), holder)
  redis.call('PEXPIRE', key, string.format('%d', ttl))
end

if op == 'take' then
  local now, ttl, at_most = tonumber(ARGV[3]), tonumber(ARGV[4]), tonumber(ARGV[5])
  redis.call('ZREMRANGEBYSCORE', key, '-inf', string.format('%d', now))
  if not redis.call('ZSCORE', key, holder) and redis.call('ZCARD', key) >= at_most then
    return 0
  end
  lease(now, ttl)
  return 1
elseif op == 'keep' then
  lease(tonumber(ARGV[3]), tonumber(ARGV[4]))
  return 0
elseif op == 'give_back' then
  redis.call('ZREM', key, holder)
  return 0
end
return redis.error_reply('at_once.lua: the operation is take, keep or give_back')
