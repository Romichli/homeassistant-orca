// orcad looks for a native Electron executable and skips script shims.
// Start the isolated launcher without passing on the agent environment.
#include <unistd.h>
#include <string.h>
#include <stdlib.h>
#include <sys/socket.h>

int main(int argc, char **argv) {
    if (argc < 6 || strcmp(argv[1], "--serve") || strcmp(argv[2], "--serve-port"))
        return 2;
    // orcad uses an IPC socket to own the browser and enable local streaming.
    const char *ipc = getenv("NODE_CHANNEL_FD");
    int type = 0;
    socklen_t len = sizeof(type);
    if (!ipc || strcmp(ipc, "3") || getsockopt(3, SOL_SOCKET, SO_TYPE, &type, &len) || type != SOCK_STREAM)
        return 2;
    char *args[] = {"/usr/bin/python3", "-I", "/opt/orca-ha/scripts/browser.py",
                    "launch", argv[3], argv[argc - 1], NULL};
    char *environment[] = {"PATH=/usr/bin:/bin", "LANG=C.UTF-8", NULL};
    execve(args[0], args, environment);
    return 1;
}
