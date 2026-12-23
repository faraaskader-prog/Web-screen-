import android.media.AudioFormat;
import android.media.AudioRecord;
import android.media.MediaRecorder;
import android.net.Uri;
import android.os.Handler;
import android.os.Looper;
import android.util.Base64;
import android.util.Log;
import android.webkit.JavascriptInterface;
import android.webkit.WebView;

public class MicBridge implements Runnable {
    private final WebView web;
    private final Handler ui = new Handler(Looper.getMainLooper());
    private volatile boolean on;
    private volatile int session;

    private MicBridge(WebView w) { web = w; }

    public static void attach(WebView w) {
        MicBridge b = new MicBridge(w);
        w.getSettings().setJavaScriptEnabled(true);
        w.getSettings().setMediaPlaybackRequiresUserGesture(false);
        w.addJavascriptInterface(b, "wsMic");
        b.ui.post(b);
    }

    // Only these sites may hear the microphone.
    private boolean allowed() {
        String url = web.getUrl();
        if (url == null) return false;
        Uri u = Uri.parse(url);
        String h = u.getHost();
        return "https".equals(u.getScheme()) && ("web.whatsapp.com".equals(h)
                || "discord.com".equals(h) || "meet.google.com".equals(h));
    }

    @Override
    public void run() {
        if (allowed()) web.evaluateJavascript(JS, null);
        else on = false;
        ui.postDelayed(this, 500);
    }

    @JavascriptInterface
    public void start() {
        ui.post(new Runnable() {
            public void run() {
                if (!on && allowed()) {
                    on = true;
                    record(++session);
                }
            }
        });
    }

    @JavascriptInterface
    public void stop() { on = false; }

    private void record(final int id) {
        new Thread() {
            public void run() {
                AudioRecord r = null;
                try {
                    int min = AudioRecord.getMinBufferSize(48000,
                            AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT);
                    r = new AudioRecord(MediaRecorder.AudioSource.MIC, 48000,
                            AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT,
                            Math.max(min, 19200));
                    r.startRecording();
                    byte[] buf = new byte[9600];
                    while (on && session == id) {
                        int n = r.read(buf, 0, buf.length);
                        if (n <= 0) break;
                        final String js = "window.__wsMic&&__wsMic('"
                                + Base64.encodeToString(buf, 0, n, Base64.NO_WRAP) + "')";
                        ui.post(new Runnable() {
                            public void run() {
                                if (on && allowed()) web.evaluateJavascript(js, null);
                            }
                        });
                    }
                } catch (Exception e) {
                    Log.e("MicBridge", "recording failed", e);
                } finally {
                    if (r != null) r.release();
                    if (session == id) on = false;
                }
            }
        }.start();
    }

    private static final String JS =
        "(function(){var md=navigator.mediaDevices;if(window.__wsMic||!md)return;wsMic.stop();"
      + "var orig=md.getUserMedia.bind(md),en=md.enumerateDevices.bind(md),ctx,dest,next=0,live=[];"
      + "window.__wsMic=function(b){if(!ctx)return;var s=atob(b),n=s.length>>1,"
      + "buf=ctx.createBuffer(1,n,48000),d=buf.getChannelData(0);"
      + "for(var i=0;i<n;i++){var v=s.charCodeAt(2*i)|(s.charCodeAt(2*i+1)<<8);"
      + "d[i]=(v>32767?v-65536:v)/32768}"
      + "var src=ctx.createBufferSource();src.buffer=buf;src.connect(dest);"
      + "if(next<ctx.currentTime||next>ctx.currentTime+0.5)next=ctx.currentTime+0.05;"
      + "src.start(next);next+=buf.duration};"
      + "md.getUserMedia=function(c){if(!c||!c.audio||c.video)return orig(c);"
      + "if(!ctx){ctx=new AudioContext({sampleRate:48000});dest=ctx.createMediaStreamDestination()}"
      + "return ctx.resume().then(function(){var t=dest.stream.getAudioTracks()[0].clone(),"
      + "end=t.stop.bind(t);live.push(t);"
      + "t.stop=function(){end();live=live.filter(function(x){return x!==t});"
      + "if(!live.length)wsMic.stop()};wsMic.start();return new MediaStream([t])})};"
      + "md.enumerateDevices=function(){return en().then(function(l){"
      + "if(l.some(function(x){return x.kind==='audioinput'&&x.deviceId}))return l;"
      + "return l.filter(function(x){return x.kind!=='audioinput'}).concat({deviceId:'default',"
      + "groupId:'ws',kind:'audioinput',label:'Microphone',toJSON:function(){return this}})})};"
      + "})();";
}
