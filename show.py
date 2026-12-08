import io
import sys

lines = io.open('/tmp/traveller/main.py', encoding='utf-8').read().splitlines()
start = int(sys.argv[1])
end = int(sys.argv[2])
for i in range(start - 1, min(end, len(lines))):
    print('%d %s' % (i + 1, lines[i].rstrip('\r')))
