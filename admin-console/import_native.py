"""Import a protected, read-only bundle of runtime JSONs into MariaDB."""
import sys
from app import engine,initialize,record
from native import read_bundle,import_documents,export_documents

if __name__=='__main__':
    initialize();docs=read_bundle(sys.argv[1])
    with engine.begin() as c:
        import_documents(c,docs)
        record(c,'native_import','sources','silo1',{'files':list(docs)})
        exported,report=export_documents(c)
    print('Imported',len(docs),'native files; credential hashes retained without disclosure.')
    print('Round-trip:',sum(not f['changed'] for f in report['files']),'unchanged files')
    print('Export valid:',report['valid'],'issues:',len(report['issues']))
    for issue in report['issues']:print(issue)
