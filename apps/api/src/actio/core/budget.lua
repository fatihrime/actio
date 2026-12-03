-- LOOK or ADD: what a provider's plan lets this installation send to a model, counted in
-- buckets of requests or tokens that refill steadily (budget.py).
--
-- KEYS: one per bucket.
-- ARGV: 'look' or 'add', now (us), how much later than now a bucket's last moment may be
--       and still count (us), then for each bucket its size, its period (us): how long
--       an empty one takes to be full again, and an amount.
-- Reply: one number for each bucket.
--   'look': the time (us) until its amount fits, 0 when it fits now. An amount larger
--           than the bucket's size fits a full one. Nothing is written, not even a
--           correction.
--   'add':  0. The amount was taken, or given back when it is negative: never refused,
--           and the bucket goes no lower than empty and no higher than full.
--
-- A bucket is stored as two numbers, "<full again> <written at>", in microseconds: the
-- moment it will be full again, and the moment it was last written at, the moment the
-- add that wrote it was judged at. Its key expires at the first, counted from the
-- second: a full bucket takes no key, and says no moment it was written at. It is empty
-- while the first moment is a period away from the moment a call is judged at. An
-- amount moves that moment by amount * period / size microseconds, rounded down, whether
-- it is taken or given back: rounded up, a bucket would lose the last request of a
-- burst.
--
-- Each bucket judges a call at the call's own moment, `now`, or at the moment the bucket
-- was last written at, when that is later than `now` by no more than the third argument.
-- Calls reach this script in another order than they were stamped in: a look carries the
-- moment its request arrived, and may come after the adds of requests that arrived after
-- it. A call that much behind, or less, is judged at no earlier moment than that one:
-- the moment of the bucket's last add, when that add left it short of full. One that
-- left it full left no key, and a call stamped before it is judged at its own moment. A
-- moment later still is taken for another clock's: a caller's clock ran ahead, or the
-- call was that long on its way, and the call is judged at its own. A value of one
-- number was written by the script before this one, in milliseconds: it is read as that
-- moment, and says no moment it was written at, so the call is judged at its own, and
-- the next add writes the bucket with both.
--
-- Numbers are stored with string.format('%d'), never tostring(), which keeps only 14
-- significant digits.
local mode = ARGV[1]
if mode ~= 'look' and mode ~= 'add' then
  return redis.error_reply('budget.lua: the operation is look or add')
end
local now = tonumber(ARGV[2])
local late = tonumber(ARGV[3])
local out = {}

-- How far `amount` moves a bucket's moment, rounded down either way. More than the
-- bucket holds moves it as far as all of it does.
--
-- In two parts, with period = whole * size + rest: amount * whole, which is whole, and
-- amount * rest / size, which alone is rounded. Lua's numbers are doubles, whole to the
-- unit only up to 2^53, and amount * period passes that for a day's bucket of more than
-- 104,249, where its floor is then wrong for some amounts. amount * rest stays below
-- size * size, and the floor is right for a size below 94,906,265, the square root of
-- 2^53.
local function shift(amount, size, period)
  if amount > size then amount = size end
  if amount < -size then amount = -size end
  local rest = period % size
  local whole = (period - rest) / size
  if amount >= 0 then
    return amount * whole + math.floor(amount * rest / size)
  end
  return -(-amount * whole + math.floor(-amount * rest / size))
end

for i, key in ipairs(KEYS) do
  local size = tonumber(ARGV[3 * i + 1])
  local period = tonumber(ARGV[3 * i + 2])
  local amount = tonumber(ARGV[3 * i + 3])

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
      -- The script before this one's, in milliseconds. A value that is no number at all
      -- is a full bucket.
      local before = tonumber(value)
      if before then at = before * 1000 end
    end
  end

  local empty_at = judged + period
  if at < judged then at = judged end
  -- A stored moment further away than an empty bucket's can't come from this clock: a
  -- caller's clock ran ahead, or the call is stamped before the moment the bucket was
  -- written at by more than the bound. The bucket is taken for empty, so that it isn't
  -- kept closed until that moment comes near.
  if at > empty_at then at = empty_at end

  if mode == 'look' then
    local short_for = at + shift(amount, size, period) - empty_at
    if short_for < 0 then short_for = 0 end
    out[i] = short_for
  else
    at = at + shift(amount, size, period)
    if at > empty_at then at = empty_at end
    if at <= judged then
      redis.call('DEL', key)
    else
      -- In whole milliseconds, rounded up: less than one would be 0, which the server
      -- refuses.
      redis.call('SET', key, string.format('%d %d', at, judged), 'PX',
        string.format('%d', math.ceil((at - judged) / 1000)))
    end
    out[i] = 0
  end
end

return out
