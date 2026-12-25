import re, sys

text = open(sys.argv[1]).read()

# remove ansi escapes
clean = re.sub(r'\x1B\[[0-?]*[ -/]*[@-~]', '', text)

open(sys.argv[1], "w").write(clean)

print("cleaned")
