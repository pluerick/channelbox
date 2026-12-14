const names = new Map([[0,'Clear'],[1,'Mostly clear'],[2,'Partly cloudy'],[3,'Overcast'],[45,'Fog'],[48,'Fog'],[51,'Drizzle'],[53,'Drizzle'],[55,'Drizzle'],[56,'Freezing drizzle'],[57,'Freezing drizzle'],[61,'Rain'],[63,'Rain'],[65,'Heavy rain'],[66,'Freezing rain'],[67,'Freezing rain'],[71,'Snow'],[73,'Snow'],[75,'Heavy snow'],[77,'Snow grains'],[80,'Showers'],[81,'Showers'],[82,'Heavy showers'],[85,'Snow showers'],[86,'Snow showers'],[95,'Thunderstorms'],[96,'Thunderstorms'],[99,'Thunderstorms']]);
export function weatherIcon(code) {
  if (code === 0) return 'sun';
  if (code === 1) return 'mostly-sunny';
  if (code === 2) return 'partly-cloudy';
  if (code === 3) return 'cloudy';
  if (code === 45 || code === 48) return 'fog';
  if ([51, 53, 55, 56, 57].includes(code)) return 'drizzle';
  if ([61, 63, 65, 66, 67, 80, 81, 82].includes(code)) return 'rain';
  if ([71, 73, 75, 77, 85, 86].includes(code)) return 'snow';
  if ([95, 96, 99].includes(code)) return 'storm';
  return 'unknown';
}
export function currentWeatherRow(current={}) {
  const code=current?.weather_code;
  return {temp:Number.isFinite(current?.temperature_2m)?Math.round(current.temperature_2m):null,
    condition:names.get(code)||'?',icon:weatherIcon(code)};
}
export function forecastRows(daily={}) {
  return ['TODAY','TOMORROW','NEXT DAY'].map((label,i)=>({label,date:daily.time?.[i]||null,
    high:Number.isFinite(daily.temperature_2m_max?.[i])?Math.round(daily.temperature_2m_max[i]):null,
    low:Number.isFinite(daily.temperature_2m_min?.[i])?Math.round(daily.temperature_2m_min[i]):null,
    condition:names.get(daily.weather_code?.[i])||'?',
    icon:weatherIcon(daily.weather_code?.[i])}));
}
const decode=s=>s.replace(/^<!\[CDATA\[([\s\S]*)\]\]>$/,'$1').replace(/<[^>]*>/g,'').replace(/&#(x[\da-f]+|\d+);/gi,(_,n)=>{const code=n[0].toLowerCase()==='x'?parseInt(n.slice(1),16):Number(n);return code>0&&code<=0x10ffff?String.fromCodePoint(code):'';}).replace(/&amp;/g,'&').replace(/&quot;/g,'"').replace(/&apos;/g,"'").replace(/&lt;/g,'<').replace(/&gt;/g,'>').replace(/[\x00-\x1f]/g,' ').trim().slice(0,240);
export function rssHeadlines(xml) { return [...xml.matchAll(/<item\b[^>]*>([\s\S]*?)<\/item>/gi)].map(m=>decode(m[1].match(/<title\b[^>]*>([\s\S]*?)<\/title>/i)?.[1]||'')).filter(Boolean).slice(0,40); }
export class GuideData {
  constructor(settings={}, {fetcher=globalThis.fetch,now=Date.now}={}) {
    this.fetcher=fetcher;this.now=now;this.zipCode=settings.zipCode||'';this.weather=forecastRows();this.currentWeather=currentWeatherRow();this.headlines=[];this.weatherAt=0;this.newsAt=0;this.attempt=0;this.busy=null;this.location='?';this.timezone='America/Chicago';this.controllers=new Set();
  }
  configure(data) {
    const zip=String(data.zipCode??'').trim();if(zip&&!/^\d{5}$/.test(zip))throw new Error('Enter a five-digit US ZIP code.');
    if(zip!==this.zipCode){this.zipCode=zip;this.weather=forecastRows();this.currentWeather=currentWeatherRow();this.weatherAt=0;this.location='?';this.attempt=0;}
    return this.settings();
  }
  settings(){return {zipCode:this.zipCode};}
  async text(url) {
    const abort=new AbortController();this.controllers.add(abort);const timer=setTimeout(()=>abort.abort(),7000);timer.unref?.();
    try {
      const res=await this.fetcher(url,{signal:abort.signal,redirect:'error',headers:{'User-Agent':'ChannelBox/0.4 (personal TV guide)'}});
      if(!res.ok)throw Error('Online data unavailable');
      const chunks=[];let bytes=0;for await(const chunk of res.body){bytes+=chunk.length;if(bytes>1024*1024)throw Error('Online response too large');chunks.push(Buffer.from(chunk));}return Buffer.concat(chunks).toString('utf8');
    } finally {clearTimeout(timer);this.controllers.delete(abort);}
  }
  async refresh(force=false) {
    if(this.closed)return;if(this.busy)return this.busy;if(!force&&this.now()-this.attempt<15*60000)return;this.attempt=this.now();
    const zip=this.zipCode;
    this.busy=Promise.allSettled([
      (async()=>{
        if(!zip){this.weather=forecastRows();this.currentWeather=currentWeatherRow();return;}
        try {
          const place=JSON.parse(await this.text(`https://api.zippopotam.us/us/${zip}`)).places?.[0];
          const lat=Number(place?.latitude),lon=Number(place?.longitude);if(!Number.isFinite(lat)||!Number.isFinite(lon))throw Error('ZIP unavailable');
          const query=new URLSearchParams({latitude:String(lat),longitude:String(lon),current:'temperature_2m,weather_code',daily:'temperature_2m_max,temperature_2m_min,weather_code',temperature_unit:'fahrenheit',timezone:'auto',forecast_days:'3'});
          const result=JSON.parse(await this.text('https://api.open-meteo.com/v1/forecast?'+query));
          if(zip!==this.zipCode)return;
          this.weather=forecastRows(result.daily);this.currentWeather=currentWeatherRow(result.current);this.weatherAt=this.now();this.location=String(place['place name']||zip).slice(0,80);
          try {new Intl.DateTimeFormat('en-US',{timeZone:result.timezone}).format();this.timezone=result.timezone;}catch{}
        }catch{if(zip===this.zipCode){this.weather=forecastRows();this.currentWeather=currentWeatherRow();this.weatherAt=0;}}
      })(),
      (async()=>{try{this.headlines=rssHeadlines(await this.text('https://feeds.bbci.co.uk/news/world/rss.xml'));this.newsAt=this.now();}catch{this.headlines=[];this.newsAt=0;}})()
    ]).finally(()=>{this.busy=null;if(zip!==this.zipCode&&!this.closed)void this.refresh(true);});return this.busy;
  }
  snapshot(){return {...this.settings(),currentWeather:this.currentWeather,weather:this.weather,weatherAt:this.weatherAt,location:this.location,timezone:this.timezone,headlines:this.headlines,newsAt:this.newsAt,weatherSource:'Open-Meteo / GeoNames via Zippopotam.us',newsSource:'BBC News'};}
  close(){this.closed=true;for(const abort of this.controllers)abort.abort();}
}
