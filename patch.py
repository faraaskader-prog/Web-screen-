import glob, re, struct, subprocess, zipfile, zlib

so = bytearray(open('webscreen.so', 'rb').read())
start = next(m.start() for m in re.finditer(rb'dex\n0\d\d\x00', so))
size = struct.unpack_from('<I', so, start + 32)[0]
open('old.dex', 'wb').write(so[start:start + size])

def java(main, *args):
    subprocess.run(['java', '-cp', 'lib/*', main, *args], check=True)

java('com.android.tools.smali.baksmali.Main', 'd', '--debug-info', 'false',
     '-a', '26', '-o', 'out', 'old.dex')

# Sites allowed to use the mic and camera. Add only sites you trust.
HOSTS = ['web.whatsapp.com', 'discord.com', 'meet.google.com']
R = 'Landroid/webkit/PermissionRequest;'
checks = ''.join(f'''
    const-string v1, "{h}"
    invoke-virtual {{v1, v0}}, Ljava/lang/String;->equals(Ljava/lang/Object;)Z
    move-result v1
    if-nez v1, :allow
''' for h in HOSTS)

method = f'''.method public onPermissionRequest({R})V
    .registers 4
    invoke-virtual {{p1}}, {R}->getOrigin()Landroid/net/Uri;
    move-result-object v0
    invoke-virtual {{v0}}, Landroid/net/Uri;->getHost()Ljava/lang/String;
    move-result-object v0
{checks}
    invoke-virtual {{p1}}, {R}->deny()V
    return-void
    :allow
    invoke-virtual {{p1}}, {R}->getResources()[Ljava/lang/String;
    move-result-object v0
    invoke-virtual {{p1, v0}}, {R}->grant([Ljava/lang/String;)V
    return-void
.end method'''

path = glob.glob('out/**/WsHost$7.smali', recursive=True)[0]
text = open(path).read()
text, n = re.subn(r'\.method public onPermissionRequest\(.*?\.end method',
                  lambda m: method, text, flags=re.S)
assert n == 1, 'permission method not found'
open(path, 'w').write(text)

java('com.android.tools.smali.smali.Main', 'a', '-a', '26', '-o', 'new.dex', 'out')

new = open('new.dex', 'rb').read()
print('old', size, 'new', len(new))
assert len(new) <= size, 'new dex is too big to fit, send this log to Claude'
new = bytearray(new.ljust(size, b'\0'))
# keep the original length so the native loader still matches
struct.pack_into('<I', new, 32, size)
import hashlib
new[12:32] = hashlib.sha1(new[32:]).digest()
struct.pack_into('<I', new, 8, zlib.adler32(bytes(new[12:])))
so[start:start + size] = new

with zipfile.ZipFile('webscreen-mic.levipack', 'w', zipfile.ZIP_DEFLATED) as z:
    z.write('manifest.json')
    z.writestr('webscreen.so', bytes(so))
