import glob, os, re, struct, subprocess, zipfile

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

# compile the native recorder and add it to the mod's code
sdk = os.environ['ANDROID_HOME']
jar = sorted(glob.glob(sdk + '/platforms/*/android.jar'))[-1]
d8 = sorted(glob.glob(sdk + '/build-tools/*/d8'))[-1]
os.makedirs('cls', exist_ok=True)
os.makedirs('mic', exist_ok=True)
subprocess.run(['javac', '-source', '8', '-target', '8', '-classpath', jar,
                '-d', 'cls', 'MicBridge.java'], check=True)
subprocess.run([d8, '--release', '--min-api', '26', '--lib', jar, '--output', 'mic',
                *glob.glob('cls/*.class')], check=True)
java('com.android.tools.smali.baksmali.Main', 'd', '--debug-info', 'false',
     '-a', '26', '-o', 'out', 'mic/classes.dex')

# start the recorder for every web page view the mod creates
hooks = 0
pattern = r'(invoke-virtual(?:/range)? \{([vp]\d+)[^}]*\}, \S+->setWebChromeClient\([^\n]*\n)'
add = lambda m: (m[1] + f'\n    invoke-static/range {{{m[2]} .. {m[2]}}}, '
                 'LMicBridge;->attach(Landroid/webkit/WebView;)V\n')
for f in glob.glob('out/**/*.smali', recursive=True):
    t, k = re.subn(pattern, add, open(f).read())
    if k:
        open(f, 'w').write(t)
        hooks += k
assert hooks, 'web view not found, send this log to Claude'
print('hooks', hooks)
java('com.android.tools.smali.smali.Main', 'a', '-a', '26', '-o', 'new.dex', 'out')
new = open('new.dex', 'rb').read()

# the new code is bigger, so put it at the end of the library
phoff = struct.unpack_from('<Q', so, 32)[0]
count = struct.unpack_from('<H', so, 56)[0]
heads = [list(struct.unpack_from('<IIQQQQQQ', so, phoff + 56 * i)) for i in range(count)]
loads = [h for h in heads if h[0] == 1]
va = lambda off: next(off - h[2] + h[3] for h in loads if h[2] <= off < h[2] + h[5])
note = next(i for i, h in enumerate(heads) if h[0] == 4)
align = 0x4000
up = lambda x: (x + align - 1) // align * align
new_off = up(len(so))
new_va = up(max(h[3] + h[6] for h in loads))
old_va = va(start)

# point the loader at the new copy
word = lambda o: struct.unpack_from('<I', so, o)[0]
put = lambda o, v: struct.pack_into('<I', so, o, v)
refs = sizes = 0
code = [(o, va(o)) for h in loads if h[1] & 1 for o in range(h[2], h[2] + h[5] - 32, 4)]
for o, pc in code:
    x = word(o)
    if x & 0x9f000000 == 0x90000000:  # adrp
        imm = (((x >> 5) & 0x7ffff) << 2) | ((x >> 29) & 3)
        if imm & (1 << 20):
            imm -= 1 << 21
        base = (pc & ~0xfff) + (imm << 12)
        rd = x & 31
        for q in range(o + 4, o + 24, 4):
            y = word(q)
            if y & 0xffc00000 == 0x91000000 and (y >> 5) & 31 == rd \
                    and base + ((y >> 10) & 0xfff) == old_va:
                pages = ((new_va >> 12) - (pc >> 12)) & 0x1fffff
                put(o, 0x90000000 | ((pages & 3) << 29) | ((pages >> 2) << 5) | rd)
                put(q, (y & ~(0xfff << 10)) | ((new_va & 0xfff) << 10))
                refs += 1
    elif x & 0xffe00000 == 0x52800000 and (x >> 5) & 0xffff == size & 0xffff:  # movz
        rd = x & 31
        for q in range(o + 4, o + 32, 4):
            y = word(q)
            if y == 0x72a00000 | ((size >> 16) << 5) | rd:  # movk
                put(o, 0x52800000 | ((len(new) & 0xffff) << 5) | rd)
                put(q, 0x72a00000 | ((len(new) >> 16) << 5) | rd)
                sizes += 1
                break
print('address refs', refs, 'size refs', sizes, 'new code size', len(new))
assert refs == 1 and sizes == 3, 'loader looks different, send this log to Claude'

so.extend(bytes(new_off - len(so)))
so.extend(new)
struct.pack_into('<IIQQQQQQ', so, phoff + 56 * note,
                 1, 4, new_off, new_va, new_va, len(new), len(new), align)

with zipfile.ZipFile('webscreen-mic.levipack', 'w', zipfile.ZIP_DEFLATED) as z:
    z.write('manifest.json')
    z.writestr('webscreen.so', bytes(so))
    
