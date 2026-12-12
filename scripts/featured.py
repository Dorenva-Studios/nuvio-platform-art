"""Build a single folder-only catalog in artwork order, keeping each item's own type."""
from pathlib import Path
import json,os,sys,re,time
from urllib.request import urlopen
from urllib.parse import urlencode
from cover_feed import ROOT,read_json,canonical_id,_editorial_plan,_ranking_plan,write_catalog

def combine(groups, selection):
    rows={(x['type'],x['id']):x for batch in groups.values() for x in batch}
    result=[]
    for entry in selection:
        kind=entry.get('media_type',entry.get('type'))
        key=('series' if kind=='tv' else kind,canonical_id(entry))
        if not kind:
            key=next((k for k in rows if k[1]==key[1]),key)
        if key not in rows: raise ValueError('Unmatched poster')
        result.append(rows.pop(key))
    return result

def tmdb(path,lang):
    params=('external_source=imdb&' if path.startswith('find/') else '')+urlencode(dict(api_key=os.environ['TMDB_API_KEY'],language=lang,append_to_response='external_ids'))
    for attempt in range(4):
        try:
            with urlopen('https://api.themoviedb.org/3/'+path+'?'+params,timeout=14) as response:
                return json.load(response)
        except Exception:
            time.sleep(1+attempt)
    raise RuntimeError('TMDB lookup failed for '+path) from None

def translate(row):
    media='movie' if row['type']=='movie' else 'tv'
    id=row['id']
    if id.startswith('tt'):
        found=tmdb('find/'+id,'tr-TR').get(media+'_results') or []
        return localized(row,found[0]) if found else dict(row)
    data=tmdb(media+'/'+id.split(':')[1],'tr-TR')
    external=(data.get('external_ids') or {}).get('imdb_id')
    if external and re.fullmatch('tt[0-9]+',external):row['id']=external
    return localized(row,data)

def localized(row,data):
    tr=dict(row)
    tr['name']=data.get('title') or data.get('name') or row['name']
    if data.get('poster_path'):tr['poster']='https://image.tmdb.org/t/p/w500'+data['poster_path']
    return tr

def main(mode,path):
    report=read_json(path)
    if mode=='ranking':
        # Ranking reports deliberately omit private image addresses.
        for cover in report['covers'].values():
            for item in cover['posters']:
                if not re.fullmatch('tt[0-9]+', item['id']):raise ValueError('Expected IMDb identifier')
                item['poster']='https://images.metahub.space/poster/medium/'+item['id']+'/img'
    plan=(_editorial_plan if mode=='editorial' else _ranking_plan)(report,ROOT)
    for entry in plan:
        name=entry['cover']
        if 'skip' in entry:
            if entry['skip']=='status:keep_existing':continue
            raise ValueError(name+' '+entry['skip'])
        selection=report['covers'][name]['selected' if mode=='editorial' else 'posters']
        rows=combine(entry['metas'],selection)
        if len(rows)!=(4 if mode=='editorial' else 12):raise ValueError(name+' incomplete')
        for row in rows:
            if not re.fullmatch(r'https://image[.]tmdb[.]org/t/p/[a-zA-Z0-9]+/[a-zA-Z0-9_.-]+',row['poster']):
                if not row['id'].startswith('tt'):raise ValueError('Unknown poster host')
                row['poster']='https://images.metahub.space/poster/medium/'+row['id']+'/img'
        tr=[translate(row) for row in rows]
        if mode=='editorial':
            # The editorial template keeps several recognizable background posters.
            fixed=read_json(ROOT/'scripts/editorial-background.json')[entry['slug']]
            for batch,lang in [(rows,'en-US'),(tr,'tr-TR')]:
                seen={r['id'] for r in batch}
                batch.extend(r for r in fixed[lang] if r['id'] not in seen)
        for folder,items in [('verified-catalogs',rows),('verified-catalogs-tr',tr)]:
            dest=ROOT/folder/'catalog/movie'/('cover-'+entry['slug']+'.json')
            write_catalog(dest,items)
            print(dest.name,len(items),[item['id'] for item in items])
if __name__=='__main__':main(*sys.argv[1:])
