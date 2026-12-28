// One utterance. Only a final UTF-8 transcript is written to stdout.
#import <AVFoundation/AVFoundation.h>
#import <Speech/Speech.h>
#import <Cocoa/Cocoa.h>

static AVAudioEngine *audio;
static SFSpeechRecognizer *recognizer;
static SFSpeechAudioBufferRecognitionRequest *request;
static SFSpeechRecognitionTask *task;
static NSString *words = @"";
static int revision = 0;
static BOOL finished = NO;
static BOOL localOnly = NO;

static void finish(int status) {
    if (finished) return;
    finished = YES;
    if (audio.running) {
        [audio stop];
        [audio.inputNode removeTapOnBus:0];
    }
    [request endAudio];
    [task cancel];
    if (status == 0) {
        fputs(words.UTF8String, stdout);
        fflush(stdout);
    }
    exit(status);
}

static void later(double seconds, dispatch_block_t block) {
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, (int64_t)(seconds * NSEC_PER_SEC)),
                   dispatch_get_main_queue(), block);
}

static void listenForPhrase(void) {
    recognizer = [[SFSpeechRecognizer alloc] initWithLocale:[NSLocale currentLocale]];
    if (localOnly && !recognizer.supportsOnDeviceRecognition) finish(9);
    if (!recognizer.available) finish(4);
    request = [SFSpeechAudioBufferRecognitionRequest new];
    request.shouldReportPartialResults = YES;
    if (recognizer.supportsOnDeviceRecognition) request.requiresOnDeviceRecognition = YES;
    request.contextualStrings = @[@"hBN", @"boron nitride", @"graphene", @"monolayer",
                                  @"tungsten diselenide", @"tungsten disulfide", @"WSe2", @"WS2",
                                  @"molybdenum diselenide", @"molybdenum disulfide", @"MoSe2", @"MoS2",
                                  @"5x", @"100x", @"stop listening", @"stop scan"];
    audio = [AVAudioEngine new];
    AVAudioInputNode *input = audio.inputNode;
    AVAudioFormat *format = [input outputFormatForBus:0];
    if (format.sampleRate <= 0 || format.channelCount == 0) finish(5);
    [input installTapOnBus:0 bufferSize:1024 format:format
                     block:^(AVAudioPCMBuffer *buffer, AVAudioTime *when) {
        [request appendAudioPCMBuffer:buffer];
    }];
    task = [recognizer recognitionTaskWithRequest:request
            resultHandler:^(SFSpeechRecognitionResult *result, NSError *error) {
        dispatch_async(dispatch_get_main_queue(), ^{
            if (result) {
                words = [result.bestTranscription.formattedString copy];
                if (result.isFinal) finish(0);
                NSData *data = [words dataUsingEncoding:NSUTF8StringEncoding];
                fprintf(stderr, "partial %s\n", [data base64EncodedStringWithOptions:0].UTF8String);
                fflush(stderr);
                int turn = ++revision;
                later(1.45, ^{ if (revision == turn && words.length) finish(0); });
            } else if (error) {
                // No speech detected is a normal idle turn.
                finish(error.code == 1110 ? 0 : 6);
            }
        });
    }];
    [audio prepare];
    NSError *error = nil;
    if (![audio startAndReturnError:&error]) finish(5);
    fputs("ready\n", stderr);
    fflush(stderr);
    later(9, ^{ if (!words.length) finish(0); });
    later(28, ^{ finish(7); }); // Do not submit a truncated command.
}

int main(int argc, const char *argv[]) {
    @autoreleasepool {
        if (argc == 2 && strcmp(argv[1], "--check") == 0) {
            return [[NSBundle mainBundle] objectForInfoDictionaryKey:@"NSSpeechRecognitionUsageDescription"]
                && [[NSBundle mainBundle] objectForInfoDictionaryKey:@"NSMicrophoneUsageDescription"] ? 0 : 8;
        }
        localOnly = argc == 2 && strcmp(argv[1], "--local-only") == 0;
        [NSApplication sharedApplication];
        [NSApp setActivationPolicy:NSApplicationActivationPolicyAccessory];
        [AVCaptureDevice requestAccessForMediaType:AVMediaTypeAudio completionHandler:^(BOOL allowed) {
            dispatch_async(dispatch_get_main_queue(), ^{
                if (!allowed) finish(2);
                [SFSpeechRecognizer requestAuthorization:^(SFSpeechRecognizerAuthorizationStatus status) {
                    dispatch_async(dispatch_get_main_queue(), ^{
                        if (status != SFSpeechRecognizerAuthorizationStatusAuthorized) finish(3);
                        listenForPhrase();
                    });
                }];
            });
        }];
        [NSApp run];
    }
    return 0;
}
