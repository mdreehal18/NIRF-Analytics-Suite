from database import fetch_all_colleges, fetch_all_for_college

cols = fetch_all_colleges()
print('COLLEGES:', cols)
for c in cols:
    print('\n---', c)
    d = fetch_all_for_college(c)
    for k, v in d.items():
        print('CATEGORY:', k)
        print('YEARS:', list(v.keys()))
