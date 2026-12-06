-- SPEND: take one token from every bucket, if every bucket has one. All or nothing.
--
-- KEYS: one per bucket.
-- ARGV: now (ms), how much later than now a bucket's last moment may be and still count
--       (ms), then for each bucket its size, and the time (ms) one token takes to come
--       back.
-- Reply: a list. First the wait: 0 when a token was taken from each; otherwise the time
--        (ms) until every bucket has one, and nothing was taken. Then, for each bucket in
--        the order of KEYS, two moments (ms): the one it judged the request at, and the
--        one it is full again as the call left it: after its token was taken, or, when
--        nothing was taken, as it stands, corrected as below. From those two and its rate
--        the caller works out how long until it is full, and how many tokens it has left.
--
-- A bucket is stored as two numbers, "<full again> <written at>": the moment it will be
-- full again, and the moment it was last written at, the moment the request that wrote
-- it was judged at. Taking a token moves the first moment one interval later. A bucket
-- of `size` tokens is empty when that moment is `size` intervals away, so a token may be
-- taken while it is nearer than that. A full bucket needs no key: each key expires at
-- the first moment it holds, counted from the moment its request was judged at.
--
-- Each bucket judges a request at the request's own moment, `now`, or at the moment the
-- bucket was last written at, when that is later than `now` by no more than the second
-- argument. The requests of a burst reach this script in another order than they
-- arrived in, and a request that much behind, or less, takes no token at an earlier
-- moment than the one before it. A moment later still is taken for another clock's: a
-- caller's clock ran ahead, or the request was that long on its way, and the request is
-- judged at its own. A value of one number, written before the second was kept, says no
-- moment it was written at: the request is judged at its own, and the bucket is written
-- with both.
--
-- Numbers are stored with string.format('%d'), never tostring(), which keeps only 14
-- significant digits.
local now = tonumber(ARGV[1])
local late = tonumber(ARGV[2])
local wait = 0
local judged_at = {}
local full_at = {}
local standing = {}
local corrected = {}

local function store(key, at, judged)
  redis.call('SET', key, string.format('%d %d', at, judged), 'PX', string.format('%d', at - judged))
end

-- The wait, then each bucket's moment judged at and moment full again, from `full`.
local function reply(full)
  local said = {wait}
  for i = 1, #KEYS do
    said[2 * i] = judged_at[i]
    said[2 * i + 1] = full[i]
  end
  return said
end

for i, key in ipairs(KEYS) do
  local size = tonumber(ARGV[2 * i + 1])
  local interval = tonumber(ARGV[2 * i + 2])
  local empty_for = size * interval

  local judged = now
  local at = now
  local value = redis.call('GET', key)
  if value then
    local full_again, written_at = string.match(value, '^(%d+) (%d+)$')
    if full_again then
      at = tonumber(full_again)
      written_at = tonumber(written_at)
      if written_at > now and written_at - now <= late then judged = written_at end
    else
      at = tonumber(value) or now
    end
  end

  if at < judged then at = judged end
  -- A stored moment further away than an empty bucket's can't come from this limit and
  -- this clock: the limit was loosened since, or a caller's clock ran ahead. Treat the
  -- bucket as empty, and remember to store that even if this attempt is refused.
  -- Otherwise it would stay closed until the stored moment came near.
  if at > judged + empty_for then
    at = judged + empty_for
    corrected[i] = at
  end

  standing[i] = at
  at = at + interval
  local short_for = at - empty_for - judged
  if short_for > wait then wait = short_for end
  full_at[i] = at
  judged_at[i] = judged
end

if wait > 0 then
  for i, key in ipairs(KEYS) do
    if corrected[i] then store(key, corrected[i], judged_at[i]) end
  end
  return reply(standing)
end

for i, key in ipairs(KEYS) do store(key, full_at[i], judged_at[i]) end
return reply(full_at)
