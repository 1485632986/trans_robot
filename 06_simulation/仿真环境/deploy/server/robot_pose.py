import yaml
docs = [d for d in yaml.safe_load_all(open('/tmp/ms.yaml')) if d]
d = docs[-1]
i = d['name'].index('inspection_robot')
p = d['pose'][i]['position']
print('ROBOT x=%.3f y=%.3f' % (p['x'], p['y']))
