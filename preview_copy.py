"""Read one reserved and unused Piyaso copy for a non-publishing rehearsal."""
import manual_copy as library


def preview_record(s3):
    used = {k.split('/')[-1] for k,_ in library.keys(s3,library.USED)}
    for key,_ in reversed(library.keys(s3,library.CLAIMS)):
        ident = key.split('/')[-1]
        if ident in used:
            continue
        row = library.get(s3,key)
        if (row and row['id']+'.json' == ident and
                row['id']==library.identifier(row['headline']) and
                not library.get(s3,library.USED+ident)):
            return {k:row[k] for k in ('id','headline','caption')}
    raise library.StockEmpty('Ayrılmış ve kullanılmamış cümle bulunamadı.')


if __name__=='__main__':
    import storage_client
    s3=storage_client.client()
    item=preview_record(s3)
    s3.put_object(Bucket=library.BUCKET,Key='drafts/piyaso/test-canva/tek-metin.json',
                  ContentType='application/json',Body=library.encode(item),IfNoneMatch='*')
    print('Özel test metni kaydedildi. Rezervasyonlar korunuyor.')
