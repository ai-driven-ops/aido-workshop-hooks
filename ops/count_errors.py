import sys
def count_errors(path):
    with open(path) as log:
        return sum("ERROR" in line for line in log)
print(count_errors(sys.argv[1]))
