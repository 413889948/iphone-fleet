# SPDX-License-Identifier: GPL-3.0-only
# Generate the local receiver from the pinned Manina source. See docs/native.md.
from pathlib import Path

r = Path("../src/native/airplay/receiver.c").read_text()
a = r.index("int manina_peer_allowed(")
b = r.index("static void video(", a)
r = r[:a] + """int manina_peer_allowed(const struct sockaddr_storage *addr) {
    if (addr->ss_family != AF_INET6 || !getenv("MANINA_PHONE_AWDL")) return 0;
    const struct sockaddr_in6 *v=(const struct sockaddr_in6 *)addr;
    struct in6_addr allow;
    if (inet_pton(AF_INET6,getenv("MANINA_PHONE_AWDL"),&allow)!=1) return 0;
    return v->sin6_scope_id == if_nametoindex("awdl0") && IN6_ARE_ADDR_EQUAL(&allow,&v->sin6_addr);
}
static void show_pin(void *ctx, char *pin) {
    if (!pin || strlen(pin)!=4 || strspn(pin,"0123456789")!=4) return;
    event('K',pin,4,0);
}
""" + r[b:]
r = (
    r.replace("int *len) { *len = 0; return NULL; }", "int *len) { *len = -2; return NULL; }")
    .replace(".passwd=password,", ".display_pin=show_pin, .passwd=password,")
    .replace("mac, 6, 0, &err", "mac, 6, 1, &err")
    .replace(
        "raop_t *r = raop_init(&cb);",
        "dnssd_set_peer_to_peer(dns, 1);\n    raop_t *r = raop_init(&cb);",
    )
    .replace("raop_set_dnssd(r, dns);", 'raop_set_plist(r, "pin", 0);\n    raop_set_dnssd(r, dns);')
)
Path("receiver.c").write_text(r)
r = (
    r.replace(
        "static void register_client(void *ctx, const char *id, const char *pk, const char *name) {}",
        """static char approved[256];
static pthread_mutex_t reg_lock=PTHREAD_MUTEX_INITIALIZER;
static void register_client(void *ctx, const char *id, const char *pk, const char *name) {
    if(!pk || !*pk || strlen(pk)>=sizeof(approved))return;
    pthread_mutex_lock(&reg_lock);
    if(!approved[0])snprintf(approved,sizeof(approved),"%s",pk);
    pthread_mutex_unlock(&reg_lock);
    event('A',NULL,0,0);
}""",
    )
    .replace(
        "static bool registered(void *ctx, const char *key) { return false; }",
        """static bool registered(void *ctx,const char*key){
    pthread_mutex_lock(&reg_lock);
    bool ok=key && *key && approved[0] && strcmp(approved,key)==0;
    pthread_mutex_unlock(&reg_lock);
    event(ok?'Y':'N',NULL,0,0);return ok;
}""",
    )
    .replace(
        "static void quiet(void *ctx, int level, const char *msg) {}",
        """static void quiet(void *ctx, int level, const char *msg) {
    if(level<=4) {
        const char *category = strstr(msg,"timeout")?"timeout":strstr(msg,"pair")?"pairing":strstr(msg,"socket")?"socket":strstr(msg,"connect")?"connect":strstr(msg,"client")?"client":"other";
        event('L',category,strlen(category),level);
    }
}""",
    )
    .replace(
        'return v->sin6_scope_id == if_nametoindex("awdl0") && IN6_ARE_ADDR_EQUAL(&allow,&v->sin6_addr);',
        "bool allowed=v->sin6_scope_id == if_nametoindex(\"awdl0\") && IN6_ARE_ADDR_EQUAL(&allow,&v->sin6_addr); if(!allowed)event('X',NULL,0,0); return allowed;",
    )
)
Path("receiver.c").write_text(r)
# This standalone gateway never transfers an open session to another process.
r = r.replace("keep_video(d->data, d->data_len);", "/* no disk GOP cache */")
for assertion in [
    ".display_pin=show_pin",
    "dnssd_set_peer_to_peer(dns, 1)",
    "MANINA_PHONE_AWDL",
    "event('A'",
    "/* no disk GOP cache */",
]:
    if assertion not in r:
        raise RuntimeError("incompatible receiver source")
Path("receiver.c").write_text(r)
